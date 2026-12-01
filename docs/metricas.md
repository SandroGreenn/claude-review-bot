# Métricas e painel

## De onde vem cada dado

| Dado | Fonte | Momento |
|---|---|---|
| Custo, tokens, duração, turnos | Arquivo de execução da action (`execution_file`, mensagem `result`) | Fim do review |
| Findings (categoria, severidade, confiança, comentado ou não, learnings citados) | Saída estruturada (`--json-schema` → `structured_output`) | Fim do review |
| 👍/👎 e respostas humanas | API REST do GitHub (comentários de review trazem o resumo de reações) | Coletor, a cada hora |
| Thread resolvida / código alterado depois do comentário | GraphQL do GitHub (`reviewThreads.isResolved`, `isOutdated`) | Coletor |
| Estado do PR | API REST do GitHub | Coletor |
| Custo faturado por dia e modelo | Anthropic Usage & Cost Analytics API (Admin key, só na VM) | Coletor (atraso de 4h–24h da fonte) |

O GitHub **não envia webhook de reações**, por isso o feedback vem de um coletor agendado. Ele revisita PRs
revisados nos últimos 30 dias que estão abertos ou fecharam há menos de 7 dias.

A ligação comentário → finding é feita pelo marcador que o prompt exige no fim de cada comentário inline:
`<!-- review-bot run=<owner/repo>#<run_id>#<attempt> id=F3 -->`.

## Desfecho de cada finding (`v_finding_outcome.outcome`)

Avaliado nesta ordem:

| Desfecho | Regra |
|---|---|
| `not_posted` | Ficou abaixo da confiança mínima e não virou comentário |
| `rejected` | Recebeu ao menos um 👎 |
| `accepted` | Recebeu 👍 **ou** o código daquele ponto mudou depois do comentário (`isOutdated`) |
| `dismissed` | Thread resolvida sem mudança no código |
| `pending` | PR ainda aberto, sem sinal |
| `ignored` | PR fechado/mergeado sem nenhum sinal |

**Precisão** = `accepted / (accepted + rejected + dismissed + ignored)`.

Limitações conhecidas, para o time combinar:
- `isOutdated` também acontece quando outra mudança mexe nas mesmas linhas. Superestima um pouco a aceitação.
- `ignored` conta como erro. Se o time não costuma reagir, a precisão fica subestimada. Por isso o piloto
  deve combinar: **reaja com 👍/👎 nos comentários do bot**.
- Findings `not_posted` não entram na precisão, mas servem para calibrar o limiar: se muitos `not_posted`
  com confiança 0.6–0.7 parecem bons, dá para baixar o limiar.

## Views prontas no SQLite

- `v_finding_outcome`: um finding por linha, com desfecho e sinais.
- `v_precision_weekly`: precisão por semana e repositório.
- `v_pr_cost`: custo, execuções e comentários por PR.

## Consultas para o Metabase

Conecte o Metabase como banco **SQLite** em `/data/reviews.db` e crie perguntas com o SQL abaixo.

**Precisão por semana (todos os repos)**
```sql
SELECT run_week,
       SUM(accepted) AS aceitos, SUM(rejected + dismissed + ignored) AS ruido,
       ROUND(1.0 * SUM(accepted) / NULLIF(SUM(accepted + rejected + dismissed + ignored), 0), 3) AS precisao
FROM v_precision_weekly
GROUP BY run_week ORDER BY run_week;
```

**Desfecho por categoria (últimos 30 dias)**
```sql
SELECT category, outcome, COUNT(*) AS findings
FROM v_finding_outcome
WHERE run_day >= date('now', '-30 days') AND commented = 1
GROUP BY category, outcome;
```

**Custo por dia: estimado (Claude Code) x faturado (Anthropic)**
```sql
SELECT d.day,
       ROUND((SELECT SUM(cost_usd) FROM review_runs WHERE date(created_at) = d.day), 2) AS estimado_usd,
       ROUND(SUM(d.amount_usd), 2) AS faturado_usd
FROM anthropic_daily_cost d
GROUP BY d.day ORDER BY d.day;
```

**Custo médio por PR e por 100 linhas alteradas**
```sql
SELECT repo,
       COUNT(*) AS prs,
       ROUND(AVG(cost_usd), 2) AS custo_medio_pr,
       ROUND(100.0 * SUM(cost_usd) / NULLIF(SUM(lines_changed), 0), 3) AS custo_por_100_linhas
FROM v_pr_cost GROUP BY repo ORDER BY prs DESC;
```

**Bugs graves aceitos (o "valor" do bot)**
```sql
SELECT run_day, repo, pr_number, severity, category, title, comment_url
FROM v_finding_outcome
WHERE outcome = 'accepted' AND severity IN ('critical', 'high')
ORDER BY run_day DESC;
```

**Efeito de cada learning**
```sql
SELECT j.value AS learning,
       SUM(o.outcome = 'accepted') AS aceitos,
       SUM(o.outcome IN ('rejected', 'dismissed', 'ignored')) AS rejeitados
FROM v_finding_outcome o, json_each(o.learning_refs) j
WHERE o.commented = 1
GROUP BY j.value ORDER BY aceitos + rejeitados DESC;
```

## Relatório semanal de learnings

```bash
docker compose exec collector python -m reviewbot.learnings --days 30 --min-count 3 > relatorio.md
```

Mostra os grupos repositório × categoria mais rejeitados que aceitos (candidatos a "não comentar"),
os acertos de alta severidade e o desempenho de cada learning existente.
