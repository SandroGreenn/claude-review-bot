# hub (reviewhub)

Serviço da VM: recebe o resultado de cada review do CI, coleta o feedback do time no GitHub, mantém a
memória de descartes e serve o painel. Contrato completo em [`../docs/contrato.md`](../docs/contrato.md).

| Processo | Comando | Faz |
|---|---|---|
| API + painel | `uvicorn --factory reviewhub.api:app_factory` | `/v1/*` (CI, bearer), `/api/*` (painel, atrás do oauth2-proxy), `/` (arquivos de `web/`) |
| Coletor | `python -m reviewhub.collector --loop 3600` | sincroniza o repo de contexto, sinais de feedback, backfill pelos marcadores, classificação das respostas (Haiku), memória de descartes, custo faturado |
| Relatório | `python -m reviewhub.learnings --days 30 [--team x]` | Markdown semanal: ruído, acertos, regras, memórias candidatas a regra |

## Variáveis de ambiente

| Variável | Quem usa | Para quê |
|---|---|---|
| `INGEST_TOKEN` | API | bearer do CI em `/v1/*` (obrigatória); no CI é o secret `HUB_TOKEN` |
| `REVIEWHUB_DB` | ambos | caminho do SQLite (padrão `/data/reviews.db`) |
| `REVIEWHUB_WEB_DIR` | API | pasta do painel (padrão `hub/web`) |
| `PANEL_ALLOW_ANONYMOUS` | API | `1` só em desenvolvimento local: libera `/api/*` sem `X-Forwarded-User` |
| `CONTEXT_DIR` | ambos | onde fica o checkout do repo de contexto |
| `CONTEXT_REPO_URL` | coletor | URL https do repo de contexto (`https://github.com/minha-org/review-context.git`) |
| `CONTEXT_TOKEN` | coletor | token só leitura do repo de contexto (vai em header, não fica no `.git/config`) |
| `CONTEXT_REPO_WEB_URL` | ambos | opcional; padrão derivado de `CONTEXT_REPO_URL` (links de regras no painel) |
| `GITHUB_TOKEN` | coletor | só leitura de pull requests nos repos configurados |
| `ANTHROPIC_API_KEY` | coletor | classificador de respostas (Claude Haiku 5.5); sem ela, as respostas não são classificadas |
| `ANTHROPIC_ADMIN_KEY` + `ANTHROPIC_WORKSPACE_ID` | coletor | opcional: custo faturado do workspace de review |
| `LOOKBACK_DAYS` | coletor | janela de PRs acompanhados (padrão 30) |

Intervalo do coletor: argumento `--loop SEGUNDOS` (no compose, `COLLECT_INTERVAL_SECONDS`).

## Rodar local

```bash
cd hub
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q

# painel com dados de exemplo
.venv/bin/python -m reviewhub.fixtures web-fixtures        # JSON de cada rota (para o front)
INGEST_TOKEN=dev PANEL_ALLOW_ANONYMOUS=1 REVIEWHUB_DB=./dev.db \
  .venv/bin/uvicorn --factory reviewhub.api:app_factory --reload
```

Para popular o `dev.db` com o mesmo cenário dos fixtures:

```bash
REVIEWHUB_DB=./dev.db .venv/bin/python -c "
from pathlib import Path; from reviewhub import db, context_sync, fixtures
c = db.connect(); db.init(c)
context_sync.load(c, fixtures.write_context(Path('/tmp/ctx-demo')), 'https://github.com/minha-org/review-context')
fixtures.seed(c)"
```
