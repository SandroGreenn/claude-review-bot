"""Coletor agendado: lê o feedback humano dos comentários do bot e o custo real na Anthropic.

O GitHub não envia webhook para reações, então o feedback é buscado periodicamente:
  - reações 👍/👎 em cada comentário inline do bot
  - respostas humanas na thread
  - thread resolvida? / ficou "outdated" (o código naquele ponto mudou)?
  - estado do PR (aberto, fechado, mergeado)

Uso:
  python -m reviewbot.collector --once
  python -m reviewbot.collector --loop 3600
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import db
from .github import GitHub

log = logging.getLogger("reviewbot.collector")

# Marcador que o prompt manda o Claude colocar no fim de cada comentário inline.
MARKER_RE = re.compile(r"<!--\s*review-bot\s+run=(\S+)\s+id=(\S+?)\s*-->")


def prs_to_check(conn: sqlite3.Connection, lookback_days: int) -> list[tuple[str, int]]:
    """PRs revisados na janela que ainda estão abertos ou fecharam há menos de 7 dias
    (reações costumam chegar depois do merge)."""
    rows = conn.execute(
        """
        SELECT DISTINCT r.repo, r.pr_number
        FROM review_runs r
        LEFT JOIN pull_requests p ON p.repo = r.repo AND p.pr_number = r.pr_number
        WHERE r.created_at >= datetime('now', ?)
          AND (p.state IS NULL OR p.state = 'open' OR p.closed_at >= datetime('now', '-7 days'))
        ORDER BY r.repo, r.pr_number
        """,
        (f"-{lookback_days} days",),
    ).fetchall()
    return [(r["repo"], r["pr_number"]) for r in rows]


def collect_pr(conn: sqlite3.Connection, gh: GitHub, repo: str, number: int) -> int:
    """Atualiza feedback de todos os findings comentados neste PR. Retorna quantos foram ligados."""
    pull = gh.get_pull(repo, number)
    if pull.get("merged_at"):
        state = "merged"
    elif pull.get("state") == "closed":
        state = "closed"
    else:
        state = "open"

    comments = list(gh.review_comments(repo, number))
    replies: dict[int, int] = {}
    for c in comments:
        parent = c.get("in_reply_to_id")
        if parent and not MARKER_RE.search(c.get("body") or "") and c.get("user", {}).get("type") != "Bot":
            replies[parent] = replies.get(parent, 0) + 1

    threads = gh.review_threads(repo, number)

    linked = 0
    with db.tx(conn):
        conn.execute(
            """
            INSERT INTO pull_requests (repo, pr_number, state, merged_at, closed_at, last_checked_at)
            VALUES (?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT (repo, pr_number) DO UPDATE SET
                state = excluded.state, merged_at = excluded.merged_at,
                closed_at = excluded.closed_at, last_checked_at = excluded.last_checked_at
            """,
            (repo, number, state, db.to_sql_ts(pull.get("merged_at")), db.to_sql_ts(pull.get("closed_at"))),
        )
        for c in comments:
            m = MARKER_RE.search(c.get("body") or "")
            if not m:
                continue
            run_key, finding_key = m.groups()
            row = conn.execute(
                "SELECT f.id FROM findings f JOIN review_runs r ON r.id = f.run_id"
                " WHERE r.run_key = ? AND f.finding_key = ?",
                (run_key, finding_key),
            ).fetchone()
            if row is None:
                log.warning("comentário %s sem finding correspondente (%s %s)", c["id"], run_key, finding_key)
                continue
            reactions = c.get("reactions") or {}
            thread = threads.get(c["id"], {})
            conn.execute(
                """
                INSERT INTO finding_feedback (finding_id, comment_id, comment_url, thumbs_up, thumbs_down,
                    human_replies, is_resolved, is_outdated, last_checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT (finding_id) DO UPDATE SET
                    comment_id = excluded.comment_id, comment_url = excluded.comment_url,
                    thumbs_up = excluded.thumbs_up, thumbs_down = excluded.thumbs_down,
                    human_replies = excluded.human_replies, is_resolved = excluded.is_resolved,
                    is_outdated = excluded.is_outdated, last_checked_at = excluded.last_checked_at
                """,
                (
                    row["id"], c["id"], c.get("html_url"),
                    int(reactions.get("+1", 0)), int(reactions.get("-1", 0)),
                    replies.get(c["id"], 0),
                    int(bool(thread.get("isResolved"))), int(bool(thread.get("isOutdated"))),
                ),
            )
            linked += 1
    return linked


def sync_anthropic_cost(conn: sqlite3.Connection, client, workspace_id: str, days: int = 7) -> int:
    """Puxa o custo real (Usage & Cost Analytics API) do workspace de review, por dia e modelo.

    Requer uma Admin API key (sk-ant-admin...) — fica só na VM, nunca no CI.
    Os dados chegam com atraso de ~4h a 24h; por isso a janela é re-sincronizada inteira a cada rodada.
    """
    end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=days)
    n = 0
    rows = client.beta.organization.analytics.cost.list(
        starting_at=start,
        ending_at=end,
        time_bucket_width="1d",
        group_by=["model"],
        workspace_ids=[workspace_id],
        limit=1000,
    )
    with db.tx(conn):
        for item in rows:  # o iterator do SDK busca as próximas páginas sozinho
            conn.execute(
                """
                INSERT INTO anthropic_daily_cost (day, workspace_id, model, amount_usd, list_usd, requests, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT (day, workspace_id, model) DO UPDATE SET
                    amount_usd = excluded.amount_usd, list_usd = excluded.list_usd,
                    requests = excluded.requests, synced_at = excluded.synced_at
                """,
                (
                    item.starting_at.date().isoformat(),
                    workspace_id,
                    item.group.model or "unknown",
                    float(item.cost.amount) / 100,  # a API devolve centavos (string decimal)
                    float(item.cost.list_amount) / 100,
                    item.cost.requests,
                ),
            )
            n += 1
    return n


def run_once(conn: sqlite3.Connection, gh: GitHub, lookback_days: int, anthropic_client=None,
             workspace_id: str | None = None) -> None:
    prs = prs_to_check(conn, lookback_days)
    log.info("verificando %d PRs", len(prs))
    for repo, number in prs:
        try:
            linked = collect_pr(conn, gh, repo, number)
            log.info("%s#%d: %d comentários ligados", repo, number, linked)
        except Exception:  # um PR com erro (ex.: repo sem acesso) não derruba a rodada
            log.exception("falha ao coletar %s#%d", repo, number)
    if anthropic_client is not None and workspace_id:
        try:
            log.info("custo Anthropic: %d linhas sincronizadas",
                     sync_anthropic_cost(conn, anthropic_client, workspace_id))
        except Exception:
            log.exception("falha ao sincronizar custo da Anthropic")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--loop", type=int, metavar="SEGUNDOS")
    parser.add_argument("--lookback-days", type=int, default=int(os.environ.get("LOOKBACK_DAYS", "30")))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    conn = db.connect()
    db.init(conn)
    gh = GitHub(os.environ["GITHUB_TOKEN"])

    anthropic_client = None
    workspace_id = os.environ.get("ANTHROPIC_WORKSPACE_ID")
    if os.environ.get("ANTHROPIC_ADMIN_KEY") and workspace_id:
        import anthropic

        anthropic_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_ADMIN_KEY"])

    while True:
        run_once(conn, gh, args.lookback_days, anthropic_client, workspace_id)
        if args.once:
            return
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
