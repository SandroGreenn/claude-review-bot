# claude-review-bot

Review automático de pull requests com Claude, com **regras da casa versionadas** e **métricas próprias**
(precisão, custo, efeito de cada regra) guardadas em SQLite numa VM.

> Proposta para discussão. Leia primeiro **[docs/proposta.md](docs/proposta.md)**: problema, arquitetura,
> custos, segurança, plano de piloto e decisões pendentes.

## Como funciona

1. Um PR é aberto ou recebe push. O repositório chama o **workflow reutilizável** deste projeto.
2. O workflow faz checkout do PR e do repositório **`review-learnings`** (regras e aprendizados da organização).
3. A [`anthropics/claude-code-action`](https://github.com/anthropics/claude-code-action) revisa o PR,
   comenta inline só o que passa do limiar de confiança e devolve todos os findings como JSON validado.
4. Um step envia findings, custo e tokens para a **API de ingestão** na VM (SQLite).
5. Um **coletor** agendado busca no GitHub o feedback humano (👍/👎, threads resolvidas, código alterado)
   e na Anthropic o custo faturado.
6. O **Metabase** mostra o painel, e um **relatório semanal** sugere novos learnings, que um techlead aprova via PR.

## Estrutura

```
.github/workflows/review.yml   workflow reutilizável (o que cada repo chama)
.github/workflows/ci.yml       testes deste projeto
examples/caller.yml            o arquivo que cada repositório adiciona
learnings-template/            esqueleto do repositório review-learnings (REVIEW.md + learnings/)
server/                        API de ingestão, coletor, relatório de learnings (Python, SQLite)
  reviewbot/schema.sql         tabelas e views de métricas
deploy/                        docker-compose da VM: API, coletor, Litestream, Metabase, Caddy
docs/proposta.md               proposta para os techleads
docs/metricas.md               definição das métricas e consultas do painel
```

## Implantação (piloto)

### 1. Conta da Anthropic isolada
No Console da organização (platform.claude.com):
- crie um **workspace** `code-review-ci`, defina um **limite de gasto mensal** e gere uma **API key** nele;
- opcional, para o custo faturado no painel: gere uma **Admin API key** (fica só na VM) e anote o id do workspace.

Alternativa sem key guardada no GitHub: Workload Identity Federation. A action aceita
`anthropic_federation_rule_id` / `anthropic_organization_id` no lugar de `anthropic_api_key`.

### 2. Repositório de learnings
Crie um repositório **privado** `review-learnings` a partir de [`learnings-template/`](learnings-template/)
e um token **só leitura** para ele (fine-grained PAT ou GitHub App).

### 3. VM
```bash
git clone <este repositório> && cd claude-review-bot/deploy
cp .env.example .env        # preencha: DOMAIN, INGEST_TOKEN, GITHUB_TOKEN, bucket de backup...
docker compose run --rm litestream restore -if-replica-exists /data/reviews.db   # só em VM nova
docker compose up -d --build
curl https://$DOMAIN/healthz
```
Metabase: `ssh -L 3000:localhost:3000 <vm>` → http://localhost:3000 → adicionar banco **SQLite** com o
caminho `/data/reviews.db` → criar as perguntas de [docs/metricas.md](docs/metricas.md).

### 4. Secrets da organização no GitHub
Liberados só para os repositórios do piloto:

| Secret | Valor |
|---|---|
| `CLAUDE_REVIEW_ANTHROPIC_API_KEY` | key do workspace `code-review-ci` |
| `CLAUDE_REVIEW_LEARNINGS_TOKEN` | token só leitura do `review-learnings` |
| `CLAUDE_REVIEW_METRICS_TOKEN` | mesmo valor de `INGEST_TOKEN` da VM |

Instale também a GitHub App do Claude nos repositórios do piloto (ou rode `/install-github-app` no Claude Code).

### 5. Ativar em um repositório
Copie [`examples/caller.yml`](examples/caller.yml) para `.github/workflows/claude-review.yml` e ajuste
`uses:` / `learnings_repo` / `metrics_url`. Para produção, mova este projeto para a organização e fixe
uma tag (`@v1`).

## Parâmetros do workflow

| Input | Padrão | Uso |
|---|---|---|
| `learnings_repo` | (obrigatório) | `org/review-learnings` |
| `learnings_ref` | `main` | branch/tag dos learnings |
| `model` | `claude-opus-5-5` | `claude-sonnet-5-5` para repositórios de baixo risco |
| `max_turns` | `40` | teto de turnos do agente |
| `min_confidence` | `0.7` | limiar para virar comentário (o resto só vai para as métricas) |
| `metrics_url` | vazio | URL da API de ingestão; vazio = não envia |

## Desenvolvimento

```bash
cd server
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
```

Rodar local:
```bash
INGEST_TOKEN=dev REVIEWBOT_DB=./dev.db .venv/bin/uvicorn --factory reviewbot.api:app_factory --reload
GITHUB_TOKEN=... REVIEWBOT_DB=./dev.db .venv/bin/python -m reviewbot.collector --once
REVIEWBOT_DB=./dev.db .venv/bin/python -m reviewbot.learnings --days 30
```
