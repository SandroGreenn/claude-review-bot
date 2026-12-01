"""Relatório semanal: ruído, acertos, desempenho das regras e memórias candidatas a regra.

O hub só sugere. Toda regra nova vira PR no repo de contexto, revisado por um techlead.

Uso:
  python -m reviewhub.learnings --days 30 --min-count 3 [--team techfin] > relatorio.md
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import unicodedata
from datetime import date, timedelta
from urllib.parse import quote

from . import db, insights
from .models import SOURCE_LABELS

RULE_TEMPLATE = """---
title: {title}
severity: AJUSTA
repos: {repo}
paths: {path}
reference:
active: true
---
Não comentar: {reason}

(Escrita a partir de {count} contestações do time. Ajuste o texto antes de aprovar o PR.)
"""


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "regra"


def _link(url: str | None, text: str) -> str:
    return f"[{text}]({url})" if url else text


def build_report(conn: sqlite3.Connection, days: int = 30, min_count: int = 3, team: str | None = None,
                 today: date | None = None) -> str:
    today = today or date.today()
    start, end = (today - timedelta(days=days - 1)).isoformat(), today.isoformat()
    rows = insights.published(conn, team, start, end)
    lab = insights.labels(conn)
    base_row = conn.execute("SELECT value FROM context_meta WHERE key = 'context_repo_url'").fetchone()
    base_url = base_row["value"] if base_row else None
    title = f"# Review automático: relatório de {start} a {end}" + (f" ({lab['team'](team)})" if team else "")
    out = [title, ""]

    total = insights.total_group(rows)
    rate = f"{total['hit_rate']:.0%}" if total["hit_rate"] is not None else "—"
    out += ["## Visão geral", "",
            f"- Comentários publicados: **{len(rows)}**",
            f"- Acertos: {total['useful']} · erros: {total['rejected']} contestados + {total['ignored']} ignorados"
            f" · aguardando: {total['pending']}",
            f"- Taxa de acerto: **{rate}**", ""]

    # ruído: repo x lente/regra com mais erro do que acerto
    noisy: dict[tuple[str, str], dict] = {}
    for r in rows:
        dim = f"regra {r['rule']}" if r.get("rule") else SOURCE_LABELS.get(r.get("source"), r.get("source") or "?")
        g = noisy.setdefault((r["repo"], dim), {"bad": 0, "good": 0, "examples": []})
        if r["outcome"] in ("rejected", "ignored"):
            g["bad"] += 1
            if len(g["examples"]) < 3:
                g["examples"].append(r)
        elif r["outcome"] == "useful":
            g["good"] += 1
    out += ["## Ruído: mais erros do que acertos", ""]
    flagged = [(k, g) for k, g in noisy.items() if g["bad"] >= min_count and g["bad"] > g["good"]]
    if not flagged:
        out += ["Nenhum grupo passou do limite.", ""]
    for (repo, dim), g in sorted(flagged, key=lambda kv: -kv[1]["bad"]):
        out.append(f"### {repo} · {dim}: {g['bad']} erros, {g['good']} acertos")
        for e in g["examples"]:
            why = f" (dev: {e['reply_reason']})" if e.get("reply_reason") else ""
            out.append(f"- `{e.get('path') or 'geral'}` {_link(e.get('comment_url'), e.get('title') or 'comentário')}"
                       f" · _{e['outcome']}_{why}")
        out.append("")

    hits = [r for r in rows if r["outcome"] == "useful" and r.get("timing") == "corrigir_agora"][:15]
    out += ["## Acertos que bloqueariam o deploy", ""]
    out += [f"- **{h['repo']}#{h['pr_number']}** [{lab['source'](h.get('source') or '')}] `{h.get('path') or 'geral'}` "
            f"{_link(h.get('comment_url'), h.get('title') or 'comentário')}" for h in hits] or ["Nenhum no período."]
    out.append("")

    rule_data = insights.rules(conn, team, start, end, today)["rules"]
    out += ["## Desempenho das regras", "", "| regra | comentários | acertos | erros | taxa |", "|---|---|---|---|---|"]
    for r in sorted(rule_data, key=lambda r: -r["comments"]):
        taxa = f"{r['hit_rate']:.0%}" if r["hit_rate"] is not None else "—"
        flag = " ⚠️" if r["comments"] == 0 else ""
        out.append(f"| {_link(r['url'], r['id'])}{flag} | {r['comments']} | {r['useful']} | "
                   f"{r['rejected'] + r['ignored']} | {taxa} |")
    if not rule_data:
        out.append("| (repo de contexto ainda não sincronizado) | | | | |")
    out += ["", "⚠️ = nenhum comentário no período: confira se a regra ainda faz sentido ou se os `paths` estão certos.", ""]

    params: list = []
    team_sql = ""
    if team:
        team_sql = "AND team = ?"
        params.append(team)
    candidates = db.rows(conn, f"""
        SELECT repo, team, source, rule, COUNT(*) AS n, GROUP_CONCAT(reason, ' | ') AS reasons,
               MAX(path) AS path, MAX(title) AS title
        FROM dismissal_memory WHERE created_at >= datetime('now', '-84 days') {team_sql}
        GROUP BY repo, COALESCE(source, ''), COALESCE(rule, '') HAVING n >= 3 ORDER BY n DESC""", params)
    out += ["## Memórias que se repetem: candidatas a regra", "",
            "O time contestou o mesmo tipo de comentário 3 vezes ou mais. Vale transformar em regra versionada.", ""]
    if not candidates:
        out += ["Nenhuma candidata.", ""]
    for c in candidates:
        what = f"regra {c['rule']}" if c["rule"] else SOURCE_LABELS.get(c["source"], c["source"] or "?")
        reason = (c["reasons"] or "").split(" | ")[0]
        out.append(f"### {c['repo']} · {what}: {c['n']} contestações")
        out.append(f"- Motivos: {(c['reasons'] or '')[:400]}")
        team_id = c["team"] or "geral"
        if base_url:
            name = _slug(f"nao-comentar-{c['title'] or what}")
            body = RULE_TEMPLATE.format(title=f"Não comentar: {c['title'] or what}", repo=c["repo"].split("/")[-1],
                                        path=c["path"] or "", reason=reason, count=c["n"])
            url = (f"{base_url}/new/main/plugins/org-review/rules/teams/{quote(team_id)}"
                   f"?filename={quote(name)}.md&value={quote(body)}")
            out.append(f"- {_link(url, 'Criar regra no repo de contexto')} (abre o editor do GitHub; vira PR para revisão)")
        out.append("")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--min-count", type=int, default=3)
    parser.add_argument("--team")
    args = parser.parse_args()
    conn = db.connect()
    db.init(conn)
    print(build_report(conn, args.days, args.min_count, args.team))


if __name__ == "__main__":
    main()
