"""Relatório de candidatos a learning: o que o time rejeitou/ignorou e o que de fato pegou bug.

Gera Markdown para um techlead transformar em PR no repo de learnings
(o bot não altera os learnings sozinho: toda regra nova passa por revisão humana).

Uso:
  python -m reviewbot.learnings --days 30 --min-count 3 > relatorio.md
"""

from __future__ import annotations

import argparse
import sqlite3

from . import db


def build_report(conn: sqlite3.Connection, days: int, min_count: int) -> str:
    window = f"-{days} days"
    out = [f"# Candidatos a learning (últimos {days} dias)", ""]

    totals = conn.execute(
        """
        SELECT outcome, COUNT(*) AS n FROM v_finding_outcome
        WHERE run_day >= date('now', ?) GROUP BY outcome ORDER BY n DESC
        """,
        (window,),
    ).fetchall()
    out += ["## Visão geral", "", "| desfecho | findings |", "|---|---|"]
    out += [f"| {r['outcome']} | {r['n']} |" for r in totals] or ["| (sem dados) | 0 |"]
    out.append("")

    noisy = conn.execute(
        """
        SELECT repo, category,
               SUM(outcome IN ('rejected', 'dismissed', 'ignored')) AS bad,
               SUM(outcome = 'accepted') AS good
        FROM v_finding_outcome
        WHERE run_day >= date('now', ?) AND commented = 1
        GROUP BY repo, category
        HAVING bad >= ? AND bad > good
        ORDER BY bad DESC
        """,
        (window, min_count),
    ).fetchall()
    out += [
        "## Ruído: categorias mais rejeitadas do que aceitas",
        "",
        "Sugestão: escrever um learning do tipo \"não comentar X quando Y\" para cada grupo abaixo.",
        "",
    ]
    if not noisy:
        out += ["Nenhum grupo passou do limite.", ""]
    for g in noisy:
        out.append(f"### {g['repo']} · {g['category']} — {g['bad']} rejeitados/ignorados, {g['good']} aceitos")
        out.append("")
        examples = conn.execute(
            """
            SELECT title, path, comment_url, outcome FROM v_finding_outcome
            WHERE repo = ? AND category = ? AND run_day >= date('now', ?)
              AND outcome IN ('rejected', 'dismissed', 'ignored')
            ORDER BY thumbs_down DESC, finding_id DESC LIMIT 5
            """,
            (g["repo"], g["category"], window),
        ).fetchall()
        for e in examples:
            link = f" ([comentário]({e['comment_url']}))" if e["comment_url"] else ""
            out.append(f"- `{e['path']}` — {e['title']} · _{e['outcome']}_{link}")
        out.append("")

    hits = conn.execute(
        """
        SELECT repo, category, severity, title, path, comment_url FROM v_finding_outcome
        WHERE run_day >= date('now', ?) AND outcome = 'accepted' AND severity IN ('critical', 'high')
        ORDER BY finding_id DESC LIMIT 15
        """,
        (window,),
    ).fetchall()
    out += ["## Acertos de alta severidade", "", "Bons exemplos para reforçar nos learnings do repo.", ""]
    if not hits:
        out += ["Nenhum no período.", ""]
    for h in hits:
        link = f" ([comentário]({h['comment_url']}))" if h["comment_url"] else ""
        out.append(f"- **{h['repo']}** [{h['severity']}/{h['category']}] `{h['path']}` — {h['title']}{link}")
    out.append("")

    refs = conn.execute(
        """
        SELECT j.value AS ref,
               SUM(o.outcome = 'accepted') AS accepted,
               SUM(o.outcome IN ('rejected', 'dismissed', 'ignored')) AS rejected
        FROM v_finding_outcome o, json_each(o.learning_refs) j
        WHERE o.run_day >= date('now', ?) AND o.commented = 1
        GROUP BY j.value ORDER BY accepted + rejected DESC
        """,
        (window,),
    ).fetchall()
    out += ["## Uso dos learnings existentes", "", "| arquivo | aceitos | rejeitados |", "|---|---|---|"]
    out += [f"| `{r['ref']}` | {r['accepted']} | {r['rejected']} |" for r in refs] or ["| (nenhum citado) | | |"]
    out.append("")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--min-count", type=int, default=3)
    args = parser.parse_args()
    conn = db.connect()
    db.init(conn)
    print(build_report(conn, args.days, args.min_count))


if __name__ == "__main__":
    main()
