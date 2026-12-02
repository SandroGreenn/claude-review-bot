# Contrato entre as partes

O projeto tem duas partes que evoluem separadas e conversam só por estes formatos:

| Parte | Onde roda | Pasta neste repo | Vira |
|---|---|---|---|
| **Contexto + execução** | GitHub Actions e máquina do dev | `context/` | repositório privado `minha-org/review-context` |
| **Hub** (métricas, sinais, painel) | VM | `hub/` + `deploy/` | serviço na VM |

O review **nunca depende do hub**: se a VM estiver fora, o CI revisa e publica normalmente; o hub só perde as
métricas de custo daquela execução e recupera os comentários depois pelos marcadores (seção 4).

---

## 1. `config.toml` (em `context/plugins/org-review/config.toml`)

Fonte única de times, repositórios, tiers e limites. Lido pelo CI, pela skill local e pelo hub.

```toml
org = "minha-org"
bot_login = "github-actions[bot]"     # quem publica os reviews (token do Actions ou login da GitHub App)

[defaults]
base_branches = ["staging"]          # branch alvo revisada quando o repo não define
trigger = "auto"                     # auto = todo PR/push; comando = só com comentário "/review"
auto_approve = false                 # APPROVE quando o review sai sem achado (exige permissão no repo)

[limits]
max_diff_lines = 5000                # acima disso não revisa
max_inline_comments = 25             # excedente vai para o corpo do review
claude_timeout_minutes = 25
daily_budget_usd = 20.0              # por time, por dia; aplicado pelo hub no preflight (se o hub estiver no ar)

[[tiers]]                            # primeiro tier em que o PR cabe
name = "small"
model = "claude-sonnet-5-5"
effort = "medium"
max_budget_usd = 1.5
max_lines = 150
max_files = 5

[[tiers]]
name = "medium"
model = "claude-sonnet-5-5"
effort = "medium"
max_budget_usd = 3.0
max_lines = 600
max_files = 15

[[tiers]]
name = "large"
model = "claude-opus-5-5"
effort = "medium"
max_budget_usd = 5.0                 # sem max_lines/max_files = pega o resto

[selection]
risk_tier = "medium"                 # PR que toca arquivo de risco sobe no mínimo para este tier
risk_globs = ["*migrations/*", "*Payment*", "*payment*", "*Gateway*", "*Auth*", "*/auth/*", "*.env*"]
pci_min_tier = "medium"              # repos com pci = true sobem no mínimo para este tier

[ignore]                             # fora do review e da contagem de linhas (fnmatch, "*" casa "/")
globs = ["*.lock", "package-lock.json", "*.min.js", "dist/*", "vendor/*", "tests/*", "*/tests/*", "*.spec.*", "*.test.*"]

[[teams]]
id = "techfin"                       # slug usado em pastas de regras, métricas e filtros
name = "TechFin"
daily_budget_usd = 15.0              # opcional, sobrescreve limits.daily_budget_usd
trigger = "auto"                     # opcional, sobrescreve defaults.trigger
auto_approve = false                 # opcional

[[repos]]
name = "minha-org/greenn-back"       # owner/repo
team = "techfin"
base_branches = ["main"]             # opcional, sobrescreve defaults.base_branches
pci = false                          # opcional
docs_paths = [".eng-docs/"]          # opcional: docs de engenharia do repo; a lente engdocs confere o PR contra elas

[clickup]                            # opcional: confere "promessa x entrega" contra a tarefa linkada no PR
enabled = true                       # precisa do secret CLICKUP_TOKEN no CI; sem ele, a lente segue sem a tarefa
```

Regras de resolução:
- Repo que não está em `[[repos]]` **não é revisado** (skip `repo_nao_configurado`). Adotar um repo = 1 linha aqui + o workflow chamador.
- PR cuja base não está em `base_branches` do repo: skip `base_fora_do_escopo`.
- Valores do time sobrescrevem `[defaults]`/`[limits]`; valores do repo sobrescrevem o time.

## 2. Regras (`context/plugins/org-review/rules/`)

```
rules/<id>.md                 # todas as regras da organização, numa pasta só
```

Não há regra por time. Uma regra que só vale numa parte do produto (checkout, repasse, um domínio do greenn-back)
diz isso com `repos` e `paths`. Arquivo Markdown com cabeçalho (mesmo formato do pr-reviewer):

```markdown
---
title: Valor monetário em float
severity: BLOQUEIA            # BLOQUEIA | AJUSTA
repos: greenn-back, gateway   # opcional: restringe a estes repos (nome sem org); vazio = todos
paths: src/*, app/*           # opcional: só se algum arquivo alterado casar (fnmatch); vazio = qualquer
reference: eng-docs/dinheiro.md §2   # opcional: de onde vem a regra
active: true                  # opcional, padrão true
---
Texto da regra: o que reportar, o que não reportar e como sugerir a correção.
```

**Id da regra** = nome do arquivo sem `.md`, ex.: `dinheiro-float`, `dominio-sem-justificativa`.
Uma regra se aplica a um PR quando: está ativa, `repos` vazio ou contém o repo,
e `paths` vazio ou casa algum arquivo de produção alterado.

## 3. Saída do review (JSON validado por `--json-schema`)

Inspirado no contrato v2 do painel do Hugo e no pr-reviewer do Paulo. Cada finding carrega o **contraditório**
que sobreviveu (o agente tentou derrubar o achado no código e falhou) e **quando corrigir**.

Arquivo: `context/plugins/org-review/schema/review-output.json`.

```json
{
  "summary": "1-3 frases sobre o PR e o risco",
  "delivery": {"verdict": "entrega", "reason": "..."},
  "comments": [
    {"path": "src/fee.py", "line": 42, "start_line": null,
     "body": "Arredonda antes de somar, a soma dos repasses pode sair 1 centavo menor. Arredonde só no total.",
     "severity": "BLOQUEIA", "timing": "corrigir_agora", "origin": "introduzido",
     "source": "negocio", "title": "Arredondamento antes da soma", "rule": "dinheiro-float",
     "evidence": "trecho literal do código que prova o problema",
     "customer_impact": "seller recebe 1 centavo a menos por split",
     "counterpoint": {"argument": "o total é recalculado depois", "why_it_fails": "recalcula só a exibição, o repasse usa as parcelas"}}
  ],
  "general": [
    {"body": "...", "severity": "AJUSTA", "timing": "oportunidade", "origin": "introduzido", "source": "testes",
     "title": "Fluxo de estorno sem teste", "rule": null, "evidence": "...", "customer_impact": "...",
     "counterpoint": {"argument": "...", "why_it_fails": "..."}}
  ],
  "report_markdown": "relatório completo, com evidências, para auditoria"
}
```

- `severity`: `BLOQUEIA` (MUST) | `AJUSTA` (SHOULD)
- `timing` (quando corrigir, do painel do Hugo): `corrigir_agora` (bloqueia o deploy; todo `BLOQUEIA` é isto) |
  `proxima_parte` (pode ir numa parte seguinte da mesma tarefa) | `oportunidade` (não obrigatório, barato corrigir já) |
  `debito_tecnico` (pré-existente, merece tarefa própria)
- `origin`: `introduzido` (o PR causou) | `pre_existente` (já existia no código tocado; sempre `AJUSTA`)
- `source` (lente que achou): `negocio` | `seguranca` | `arquitetura` | `acoplamento` | `excesso` (excesso de engenharia) |
  `testes` | `engdocs` | `regras`
- `delivery.verdict` (promessa x entrega, contra a tarefa do ClickUp): `entrega` | `parcial` | `diverge` | `sem_tarefa`
- `evidence`, `customer_impact` e `counterpoint` vão para o hub e o relatório, **não** para o texto do comentário.
- Por padrão só `origin = introduzido` vira comentário no PR; `pre_existente` fica no relatório e no painel.
- `rule`: id da regra (seção 2) quando `source = regras`; senão `null`
- `comments` ancorados na linha do lado novo do diff; `general` para o que não tem linha.

## 4. Marcador nos comentários publicados

Todo comentário inline e todo item geral publicado termina com:

```
<!-- org-review run=<owner/repo>#<run_id>#<attempt> id=<C1|G1> sev=<severity> tim=<timing> src=<source> rule=<rule-id ou -> team=<team-id> -->
```

`C<n>` = inline, `G<n>` = item geral (vários itens gerais ficam no corpo do review, cada um com seu marcador).
Com isso o hub reconstrói os findings direto do GitHub quando a ingestão falhou (hub fora do ar).

## 5. Ingestão: `POST {hub}/v1/runs`

`Authorization: Bearer <INGEST_TOKEN>`. Enviado pelo `publish.py` ao fim de **toda** execução, inclusive skip e falha.
Idempotente por `run_key` (reenvio substitui).

```json
{
  "run_key": "minha-org/greenn-back#123456#1",
  "repo": "minha-org/greenn-back", "pr_number": 42, "pr_title": "...", "pr_author": "dev1",
  "base_ref": "main", "head_sha": "abc...", "previous_sha": null,
  "team": "techfin", "trigger": "auto",               "mode": "full",
  "status": "posted",                                  "skip_reason": null,
  "tier": "medium", "model": "claude-sonnet-5-5", "effort": "medium",
  "lines_changed": 320, "files_changed": 7,
  "metrics": {"cost_usd": 0.81, "duration_ms": 412000, "num_turns": 31,
              "input_tokens": 1200, "output_tokens": 9000, "cache_read_tokens": 800000, "cache_creation_tokens": 60000},
  "review_id": 998877, "review_url": "https://github.com/...#pullrequestreview-998877", "event": "COMMENT",
  "summary": "...", "delivery": {"verdict": "entrega", "reason": "..."}, "clickup_task": "86abc123",
  "findings": [
    {"key": "C1", "kind": "inline", "path": "src/fee.py", "line": 42, "start_line": null,
     "severity": "BLOQUEIA", "timing": "corrigir_agora", "origin": "introduzido",
     "source": "negocio", "title": "...", "rule": "dinheiro-float",
     "body": "...", "evidence": "...", "customer_impact": "...",
     "counterpoint": {"argument": "...", "why_it_fails": "..."}, "comment_id": 55501}
  ]
}
```

- `trigger`: `auto` | `comando`; `mode`: `full` | `incremental`
- `status`: `posted` | `skipped` | `failed`
- `skip_reason`: `repo_nao_configurado` | `base_fora_do_escopo` | `ja_revisado` | `sem_codigo_de_producao` | `nada_novo` | `diff_grande` | `orcamento` | `trigger_comando` | `draft`
- `kind`: `inline` (comentário na linha) | `general` (item no corpo; `comment_id` = id do review) |
  `report_only` (pré-existente: só relatório/painel) | `dropped` (descartado: arquivo ignorado, segredo no texto etc.)

Resposta: `201 {"run_id": <int>, "findings": <int>}`.

## 6. Preflight (opcional): `GET {hub}/v1/preflight?repo=&team=&pr=`

Bearer igual ao da ingestão. Timeout curto no CI (5 s); **erro ou timeout = segue o review**.

```json
{"allowed": true, "reason": null, "spent_today_usd": 4.2, "budget_usd": 15.0}
```

`allowed = false` com `reason = "orcamento"` quando o gasto do time hoje + `max_budget_usd` do tier passaria do orçamento
(o CI manda `max_budget_usd` como parâmetro extra `budget`).

## 6b. Memória de descartes (opcional): `GET {hub}/v1/memory?repo=&paths=a.py,b.py`

Ideia do painel do Hugo: quando o time contesta um comentário (resposta classificada como `contested` ou 👎),
o motivo vira memória do repositório e volta no prompt dos próximos reviews **como dado**, nunca como regra.
Bearer igual ao da ingestão; erro ou timeout = segue sem memória.

```json
{"memories": [{"source": "negocio", "rule": null, "path": "src/fee.py", "title": "...", "reason": "o arredondamento é exigido pelo adquirente"}]}
```

Até 5 memórias do mesmo repo, priorizando as que citam arquivos do PR, das últimas 12 semanas.
Memória que se repete 3+ vezes aparece no relatório semanal como **candidata a regra versionada**.

## 7. Desfecho de um finding publicado (hub)

Sinais coletados por até 21 dias ou até o PR fechar (o que vier antes):

| Sinal | Como |
|---|---|
| `code_changed` | o trecho a até 3 linhas do comentário mudou entre o commit revisado e o head atual (API compare do GitHub) |
| `mentioned_changed` | um arquivo citado no texto do comentário mudou depois do review |
| `reply_verdict` | respostas humanas na thread classificadas por Claude Haiku 5.5: `accepted` / `contested` / `neutral` |
| `thumbs_up` / `thumbs_down` | reações 👍 / 👎 no comentário |
| `resolved` | thread resolvida (só informativo) |
| `final` | PR fechado ou 21 dias passados |

Desfecho, nesta ordem:
1. `useful` (acerto): `code_changed` ou `mentioned_changed` ou `reply_verdict = accepted` ou `thumbs_up > thumbs_down`
2. `rejected` (erro): `reply_verdict = contested` ou `thumbs_down > thumbs_up`
3. `ignored` (erro): `final` sem nenhum sinal acima
4. `pending` (aguardando)

**Taxa de acerto** = `useful / (useful + rejected + ignored)`. Grupos com menos de 5 julgados são marcados `low_sample`.

## 8. API do painel (hub, atrás do oauth2-proxy)

Todas `GET`, JSON. Filtros comuns: `team` (id, opcional), `start`, `end` (`YYYY-MM-DD`, padrão últimos 30 dias).
O usuário logado chega no header `X-Forwarded-User` (oauth2-proxy com GitHub, restrito à org).

Objeto de grupo usado em várias respostas:
```json
{"key": "negocio", "label": "Negócio", "useful": 10, "rejected": 2, "ignored": 3, "pending": 4,
 "judged": 15, "hit_rate": 0.667, "low_sample": false}
```

| Rota | Resposta |
|---|---|
| `/api/meta` | `{"user": "login", "teams": [{"id","name"}], "repos": [{"name","team","base_branches"}], "context_repo_url": "https://github.com/minha-org/review-context", "synced_at": "..."}` |
| `/api/overview` | `{"period": {"start","end"}, "runs": {"posted","skipped","failed"}, "cost_usd", "comments", "quality": <grupo total>, "by_team": [<grupo> + "runs", "cost_usd", "budget_usd"]}` |
| `/api/quality` | `{"total": <grupo>, "by_week": [{"week": "2026-11-30", "useful","rejected","ignored","pending"}], "by_source": [<grupo>], "by_severity": [<grupo>], "by_timing": [<grupo>], "by_rule": [<grupo>], "by_model": [<grupo>], "by_team": [<grupo>], "by_repo": [<grupo>], "attention": {"rising": [{"key","label","rate_now","rate_before"}], "vanished": [{"key","label","before"}], "repeats": [{"dev","key","label","count"}]}}` |
| `/api/usage` | `{"by_team": [{"key","label","runs","cost_usd","budget_usd"}], "by_dev": [{"key","runs","comments"}], "by_repo": [{"key","runs","cost_usd"}], "by_model": [{"key","runs","input_tokens","output_tokens","cost_usd","avg_cost_usd"}], "by_tier": [...mesmo formato de by_model], "daily": [{"day","estimated_usd","billed_usd","runs"}], "skips": [{"key": "<skip_reason>", "count"}]}` |
| `/api/devs` | `{"period", "org": {"prs","valid","per_pr"}, "types": [{"key": "rule:<id>" \| "source:<lente>", "kind", "label", "useful","rejected","ignored","pending", "total", "valid", "blocking", "devs"}], "devs": [{"dev", "prs", "findings", "valid", "blocking", "per_pr", "useful","rejected","ignored","pending", "types": {"<key>": valid}, "top_types": [{"key","label","valid"}], "low_sample"}]}`. Tipo = regra citada ou, sem regra, a lente. `valid` (procedente) = publicado e não contestado. Bots (`*[bot]`) ficam de fora. |
| `/api/devs/{login}` | `{"period", "dev", "prs", "findings", "valid", "blocking", "per_pr", "org_per_pr", "low_sample", "quality": <grupo>, "types": [<tipo> + "per_pr","org_per_pr","vs_org"], "by_week", "by_severity", "by_repo", "items": [{"run_id","repo","pr_number","pr_title","run_day","key","kind","path","line","title","severity","timing","source","rule","outcome","comment_url","review_url","reply_verdict","reply_reason","type_key","type_label"}]}`. `vs_org` = frequência por PR do dev ÷ frequência por PR de todos (mesmo filtro de time e período). |
| `/api/rules` | `{"new_rule_url": "https://github.com/minha-org/review-context/new/main/plugins/org-review/rules", "rules": [{"id","title","severity","scope","repos","paths","active","url", "comments", <campos de grupo>}]}` |
| `/api/runs?limit=50&repo=&status=` | `{"runs": [{"id","run_key","repo","pr_number","pr_title","pr_author","team","status","skip_reason","mode","tier","model","cost_usd","duration_ms","comments","created_at","review_url"}]}` |
| `/api/runs/{id}` | run acima + `"summary"`, `"delivery"`, `"findings": [{"key","kind","path","line","severity","timing","origin","source","title","rule","body","evidence","customer_impact","counterpoint","comment_url","outcome","reply_verdict","reply_reason","reply_author","thumbs_up","thumbs_down","code_changed","resolved"}]` |
| `/api/memory?repo=` | `{"memories": [{"id","repo","source","rule","path","title","reason","created_at","count"}]}` (memórias de descarte, para curadoria) |

Atenção (`attention`), como no pr-reviewer:
- `rising`: origem ou regra cuja taxa de **erro** nas últimas 4 semanas subiu 20 pontos ou mais contra as 4 anteriores (3+ julgados em cada janela)
- `vanished`: origem ou regra com 3+ comentários nas 4 semanas anteriores e zero nas últimas 4
- `repeats`: dev (autor do PR) que recebeu o mesmo `source`/`rule` 3+ vezes em 14 dias
