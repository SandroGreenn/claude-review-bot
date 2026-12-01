from urllib.parse import unquote

from reviewhub import learnings
from reviewhub.collector import update_memory

from conftest import BEARER, payload


def test_report_sections_and_rule_candidate_link(client, conn):
    for i in range(3):
        p = payload(run_key=f"minha-org/greenn-back#{i}#1", pr_number=40 + i)
        client.post("/v1/runs", json=p, headers=BEARER)
    conn.execute("UPDATE findings SET reply_verdict = 'contested', reply_reason = 'Abstração planejada', final = 1 "
                 "WHERE source = 'excesso'")
    conn.execute("UPDATE findings SET code_changed = 1 WHERE source = 'negocio'")
    update_memory(conn)

    report = learnings.build_report(conn, days=30, min_count=3)
    assert "## Ruído" in report and "minha-org/greenn-back · Excesso de engenharia: 3 erros, 0 acertos" in report
    assert "## Acertos que bloqueariam o deploy" in report and "Arredondamento antes da soma" in report
    assert "| [global/dinheiro-float](" in report and "| 3 | 3 | 0 | 100% |" in report
    assert "minha-org/greenn-back · Excesso de engenharia: 3 contestações" in report
    link = next(line for line in report.splitlines() if "Criar regra no repo de contexto" in line)
    url = unquote(link)
    assert "/new/main/plugins/org-review/rules/teams/techfin?filename=nao-comentar-abstracao-sobrando.md" in url
    assert "Não comentar: Abstração planejada" in url

    team_report = learnings.build_report(conn, days=30, team="checkout")
    assert "Comentários publicados: **0**" in team_report
