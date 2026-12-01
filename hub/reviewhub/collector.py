"""Coletor agendado: sinais de feedback, backfill pelos marcadores, memória de descartes e custo faturado.

Sinais (docs/contrato.md, seção 7), sem clonar repositórios:
  - code_changed: o trecho a até 3 linhas do comentário mudou entre o commit revisado e o head (API compare)
  - mentioned_changed: arquivo citado no texto do comentário mudou depois do review
  - respostas humanas na thread (classificadas pelo Haiku), reações 👍/👎, thread resolvida
  - final: PR fechado ou 21 dias depois do review

Uso:
  python -m reviewhub.collector --once
  python -m reviewhub.collector --loop 3600
"""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import context_sync, db
from .classifier import Classifier, from_env
from .github import GitHub
from .signals import (changed_near, head_markers, mentioned_files_changed, parse_markers, path_prefix,
                      split_general_items, strip_markers)

log = logging.getLogger("reviewhub.collector")

TRACK_DAYS = 21
MAX_REPLY_CHARS = 800
PUBLISHED = ("inline", "general")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_bot(user: dict | None, bot_login: str | None) -> bool:
    user = user or {}
    login = (user.get("login") or "").lower()
    return user.get("type") == "Bot" or login.endswith("[bot]") or (bool(bot_login) and login == bot_login.lower())


def _meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM context_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


# --------------------------------------------------------------------------- descoberta

def prs_with_open_findings(conn: sqlite3.Connection, lookback_days: int) -> set[tuple[str, int]]:
    rows = conn.execute(
        f"""
        SELECT DISTINCT r.repo, r.pr_number FROM findings f JOIN runs r ON r.id = f.run_id
        WHERE f.final = 0 AND f.kind IN {PUBLISHED} AND r.created_at >= datetime('now', ?)
        """,
        (f"-{lookback_days} days",),
    ).fetchall()
    return {(r["repo"], r["pr_number"]) for r in rows}


def discover_updated_prs(conn: sqlite3.Connection, gh: GitHub, lookback_days: int, now: datetime) -> set[tuple[str, int]]:
    """PRs dos repos configurados atualizados desde a última varredura (para achar reviews que o hub não recebeu)."""
    found: set[tuple[str, int]] = set()
    repos = [r["name"] for r in conn.execute("SELECT name FROM context_repos").fetchall()]
    default_since = _iso(now - timedelta(days=lookback_days))
    for repo in repos:
        row = conn.execute("SELECT since FROM collector_cursors WHERE repo = ?", (repo,)).fetchone()
        since = row["since"] if row else default_since
        try:
            for pull in gh.pulls_updated_since(repo, since):
                found.add((repo, pull["number"]))
        except Exception:
            log.exception("falha listando PRs de %s", repo)
            continue
        conn.execute(
            "INSERT INTO collector_cursors (repo, since) VALUES (?, ?) ON CONFLICT (repo) DO UPDATE SET since = excluded.since",
            (repo, _iso(now)),
        )
    return found


# --------------------------------------------------------------------------- backfill

def backfill(conn: sqlite3.Connection, repo: str, pull: dict, inline: list[dict], reviews: list[dict]) -> int:
    """Recria, a partir dos marcadores, runs e findings que a ingestão não entregou; liga comment_id faltante."""
    occurrences: list[dict] = []
    for c in inline:
        for m in parse_markers(c.get("body")):
            occurrences.append({
                **m, "kind": "inline", "comment_id": c["id"], "path": c.get("path"),
                "line": c.get("line") or c.get("original_line"), "start_line": c.get("start_line"),
                "body": strip_markers(c.get("body")), "commit": c.get("original_commit_id") or c.get("commit_id"),
                "review_id": c.get("pull_request_review_id"), "url": c.get("html_url"),
                "at": c.get("created_at"),
            })
    heads: dict[str, str] = {}
    for rv in reviews:
        heads.update(head_markers(rv.get("body")))
    for rv in reviews:
        items = split_general_items(rv.get("body"))
        for m in parse_markers(rv.get("body")):
            if not m["id"].startswith("G"):
                continue  # R/D nunca são publicados; C fica nos comentários inline
            body = items.get(m["id"], "")
            path, line = path_prefix(body)
            occurrences.append({
                **m, "kind": "general", "comment_id": rv["id"], "path": path, "line": line, "start_line": None,
                "body": body, "commit": heads.get(m["run"]) or rv.get("commit_id"), "review_id": rv["id"],
                "url": rv.get("html_url"), "review_url": rv.get("html_url"), "at": rv.get("submitted_at"),
            })
    for occ in occurrences:
        if occ["run"] in heads:
            occ["commit"] = heads[occ["run"]]

    created = 0
    with db.tx(conn):
        for occ in occurrences:
            run = conn.execute("SELECT id, review_url FROM runs WHERE run_key = ?", (occ["run"],)).fetchone()
            if run is None:
                run_id = conn.execute(
                    """
                    INSERT INTO runs (run_key, repo, pr_number, pr_title, pr_author, base_ref, head_sha, team,
                                      status, review_id, review_url, backfilled, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'posted', ?, ?, 1, COALESCE(?, datetime('now')))
                    RETURNING id
                    """,
                    (occ["run"], repo, pull["number"], pull.get("title"), (pull.get("user") or {}).get("login"),
                     (pull.get("base") or {}).get("ref"), occ.get("commit"), occ.get("team"),
                     occ.get("review_id"), occ.get("review_url"), db.to_sql_ts(occ.get("at"))),
                ).fetchone()[0]
            else:
                run_id = run["id"]
            existing = conn.execute("SELECT id, comment_id FROM findings WHERE run_id = ? AND key = ?",
                                    (run_id, occ["id"])).fetchone()
            url = occ["url"] if occ["kind"] == "inline" else occ.get("review_url")
            if existing is not None:
                if existing["comment_id"] is None:
                    conn.execute("UPDATE findings SET comment_id = ?, comment_url = COALESCE(comment_url, ?) WHERE id = ?",
                                 (occ["comment_id"], url, existing["id"]))
                continue
            body = occ.get("body") or ""
            title = body.split(". ")[0][:80] if body else None
            conn.execute(
                """
                INSERT INTO findings (run_id, key, kind, path, line, start_line, severity, timing, source, rule,
                                      title, body, comment_id, comment_url, backfilled)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (run_id, occ["id"], occ["kind"], occ.get("path"), occ.get("line"), occ.get("start_line"),
                 occ.get("sev"), occ.get("tim"), occ.get("src"), occ.get("rule"), title, body,
                 occ["comment_id"], url),
            )
            created += 1
    return created


# --------------------------------------------------------------------------- sinais

def _replies(inline: list[dict], bot_login: str | None) -> dict[int, dict]:
    by_parent: dict[int, dict] = {}
    for c in sorted(inline, key=lambda item: item.get("created_at") or ""):
        parent = c.get("in_reply_to_id")
        if not parent or _is_bot(c.get("user"), bot_login) or parse_markers(c.get("body")):
            continue
        entry = by_parent.setdefault(parent, {"texts": [], "author": None})
        entry["texts"].append(c.get("body") or "")
        entry["author"] = (c.get("user") or {}).get("login")
    return {p: {"text": "\n---\n".join(e["texts"])[:MAX_REPLY_CHARS], "author": e["author"]}
            for p, e in by_parent.items()}


def collect_pr(conn: sqlite3.Connection, gh: GitHub, repo: str, number: int, now: datetime | None = None) -> list[dict]:
    """Backfill + sinais de um PR. Devolve as respostas novas a classificar."""
    now = now or _now()
    bot_login = _meta(conn, "bot_login")
    pull = gh.get_pull(repo, number)
    state = "merged" if pull.get("merged_at") else ("closed" if pull.get("state") == "closed" else "open")
    head_sha = (pull.get("head") or {}).get("sha")
    inline = gh.review_comments(repo, number)
    reviews = gh.reviews(repo, number)
    backfill(conn, repo, pull, inline, reviews)

    findings = db.rows(conn, f"""
        SELECT f.*, r.head_sha AS run_head_sha, r.created_at AS run_created_at
        FROM findings f JOIN runs r ON r.id = f.run_id
        WHERE r.repo = ? AND r.pr_number = ? AND f.final = 0 AND f.kind IN {PUBLISHED}
    """, (repo, number))

    by_id = {c["id"]: c for c in inline}
    replies = _replies(inline, bot_login)
    resolution = gh.thread_resolution(repo, number) if any(f["kind"] == "inline" for f in findings) else {}
    compares: dict[str, list[dict] | None] = {}
    to_classify: list[dict] = []

    with db.tx(conn):
        for f in findings:
            files = None
            base = f["run_head_sha"]
            if base and head_sha:
                if base == head_sha:
                    files = []
                else:
                    if base not in compares:
                        compares[base] = gh.compare(repo, base, head_sha)
                    files = compares[base]
            patches = {fl["filename"]: fl.get("patch") for fl in files or []}

            code_changed = f["code_changed"]
            # vale também para item geral que veio de inline fora do diff (mantém path/line)
            if not code_changed and f["path"] and f["line"] and f["path"] in patches:
                code_changed = int(changed_near(patches[f["path"]], f["line"]))
            mentioned = f["mentioned_changed"] or int(
                mentioned_files_changed(list(patches), f["body"], exclude=f["path"]))

            comment = by_id.get(f["comment_id"]) if f["kind"] == "inline" else None
            reactions = (comment or {}).get("reactions") or {}
            reply = replies.get(f["comment_id"]) if f["kind"] == "inline" else None
            reply_text = reply["text"] if reply else f["reply_text"]
            reply_author = reply["author"] if reply else f["reply_author"]
            old_enough = now - db.from_sql_ts(f["run_created_at"]) > timedelta(days=TRACK_DAYS)

            conn.execute(
                """
                UPDATE findings SET code_changed = ?, mentioned_changed = ?, thumbs_up = ?, thumbs_down = ?,
                    resolved = ?, reply_text = ?, reply_author = ?, final = ?, checked_at = ?
                WHERE id = ?
                """,
                (code_changed, mentioned,
                 int(reactions.get("+1", f["thumbs_up"])), int(reactions.get("-1", f["thumbs_down"])),
                 int(resolution.get(f["comment_id"], bool(f["resolved"]))),
                 reply_text, reply_author, int(state != "open" or old_enough), db.to_sql_ts(now), f["id"]),
            )
            if reply_text and reply_text != f["reply_classified"]:
                to_classify.append({"id": f["id"], "body": strip_markers(f["body"]), "reply": reply_text})

        conn.execute(
            """
            INSERT INTO pull_requests (repo, pr_number, state, head_sha, merged_at, closed_at, last_checked_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (repo, pr_number) DO UPDATE SET state = excluded.state, head_sha = excluded.head_sha,
                merged_at = excluded.merged_at, closed_at = excluded.closed_at, last_checked_at = excluded.last_checked_at
            """,
            (repo, number, state, head_sha, db.to_sql_ts(pull.get("merged_at")),
             db.to_sql_ts(pull.get("closed_at")), db.to_sql_ts(now)),
        )
    return to_classify


def apply_classification(conn: sqlite3.Connection, classifier: Classifier, items: list[dict]) -> int:
    if not items:
        return 0
    results = classifier.classify(items)
    texts = {it["id"]: it["reply"] for it in items}
    with db.tx(conn):
        for finding_id, (verdict, reason) in results.items():
            conn.execute(
                "UPDATE findings SET reply_verdict = ?, reply_reason = ?, reply_classified = ? WHERE id = ?",
                (verdict, reason, texts[finding_id], finding_id),
            )
    return len(results)


def update_memory(conn: sqlite3.Connection) -> int:
    """Comentário contestado (resposta `contested` ou 👎 > 👍) vira memória do repo; deixou de ser, sai."""
    contested = f"""
        f.kind IN {PUBLISHED} AND (f.reply_verdict = 'contested'
            OR (f.thumbs_down > f.thumbs_up AND COALESCE(f.reply_verdict, '') != 'accepted'))
    """
    with db.tx(conn):
        conn.execute(f"""
            INSERT INTO dismissal_memory (repo, team, source, rule, path, title, reason, finding_id, created_at, updated_at)
            SELECT r.repo, r.team, f.source, f.rule, f.path, f.title,
                   COALESCE(NULLIF(f.reply_reason, ''), NULLIF(substr(f.reply_text, 1, 300), ''), 'Marcado com 👎, sem resposta'),
                   f.id, r.created_at, datetime('now')
            FROM findings f JOIN runs r ON r.id = f.run_id
            WHERE {contested}
            ON CONFLICT (finding_id) DO UPDATE SET reason = excluded.reason, updated_at = excluded.updated_at
        """)
        removed = conn.execute(f"""
            DELETE FROM dismissal_memory WHERE finding_id IS NOT NULL AND finding_id NOT IN (
                SELECT f.id FROM findings f WHERE {contested})
        """).rowcount
    total = conn.execute("SELECT COUNT(*) FROM dismissal_memory").fetchone()[0]
    log.info("memória de descartes: %d itens (%d removidos)", total, removed)
    return total


# --------------------------------------------------------------------------- custo faturado

def sync_anthropic_cost(conn: sqlite3.Connection, client, workspace_id: str, days: int = 7) -> int:
    """Custo real (Usage & Cost Analytics API) do workspace de review, por dia e modelo. Requer Admin API key."""
    end = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=days)
    rows = client.beta.organization.analytics.cost.list(
        starting_at=start, ending_at=end, time_bucket_width="1d",
        group_by=["model"], workspace_ids=[workspace_id], limit=1000,
    )
    n = 0
    with db.tx(conn):
        for item in rows:
            conn.execute(
                """
                INSERT INTO anthropic_daily_cost (day, workspace_id, model, amount_usd, list_usd, requests, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT (day, workspace_id, model) DO UPDATE SET amount_usd = excluded.amount_usd,
                    list_usd = excluded.list_usd, requests = excluded.requests, synced_at = excluded.synced_at
                """,
                (item.starting_at.date().isoformat(), workspace_id, item.group.model or "unknown",
                 float(item.cost.amount) / 100, float(item.cost.list_amount) / 100, item.cost.requests),
            )
            n += 1
    return n


# --------------------------------------------------------------------------- rodada

def run_once(conn: sqlite3.Connection, gh: GitHub, classifier: Classifier, lookback_days: int = 30,
             anthropic_admin=None, workspace_id: str | None = None, sync_context: bool = True,
             now: datetime | None = None) -> dict:
    now = now or _now()
    stats = {"prs": 0, "errors": 0, "classified": 0}
    if sync_context:
        try:
            result = context_sync.sync(conn)
            if result:
                log.info("contexto sincronizado: %s", result)
        except Exception:
            log.exception("falha ao sincronizar o repo de contexto")

    prs = prs_with_open_findings(conn, lookback_days) | discover_updated_prs(conn, gh, lookback_days, now)
    to_classify: list[dict] = []
    for repo, number in sorted(prs):
        try:
            to_classify += collect_pr(conn, gh, repo, number, now)
            stats["prs"] += 1
        except Exception:
            stats["errors"] += 1
            log.exception("falha ao coletar %s#%d", repo, number)

    stats["classified"] = apply_classification(conn, classifier, to_classify)
    update_memory(conn)

    if anthropic_admin is not None and workspace_id:
        try:
            log.info("custo Anthropic: %d linhas", sync_anthropic_cost(conn, anthropic_admin, workspace_id))
        except Exception:
            log.exception("falha ao sincronizar custo da Anthropic")
    log.info("rodada: %s", stats)
    return stats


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
    classifier = from_env()
    admin = None
    workspace_id = os.environ.get("ANTHROPIC_WORKSPACE_ID")
    if os.environ.get("ANTHROPIC_ADMIN_KEY") and workspace_id:
        import anthropic

        admin = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_ADMIN_KEY"])

    while True:
        run_once(conn, gh, classifier, args.lookback_days, admin, workspace_id)
        if args.once:
            return
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
