# review-context

Contexto **único** do review automático de PRs da organização: a skill, as regras da organização e a configuração.
O mesmo conteúdo roda em dois lugares:

| Onde | Como |
|---|---|
| **CI** (GitHub Actions) | cada repo chama `.github/workflows/review.yml` deste repositório; o Claude roda com este plugin, só leitura, e um script publica **um** review no PR |
| **Máquina do dev** | o dev instala este repositório como plugin do Claude Code e roda `/org-review:review-pr` antes de abrir o PR: mesmas regras, mesmas lentes, nada publicado |

O hub (métricas, sinais de qualidade, painel) é opcional: fora do ar, o review roda e publica normalmente.

## Estrutura

```
.claude-plugin/marketplace.json            marketplace "review-context"
plugins/org-review/
  config.toml                              times, repos (time + branch alvo), tiers, limites, ignorados
  rules/*.md                               regras da organização (repos/paths limitam a uma parte do produto)
  skills/review-pr/                        a skill: SKILL.md, lentes, contraditório, formato
  schema/review-output.json                saída estruturada exigida no CI
  scripts/review_context.py                plan (CI) e context (local)
  scripts/publish.py                       publica no PR e envia ao hub
.github/workflows/review.yml               workflow reutilizável
examples/caller-main.yml                   o que um repo com PRs para main adiciona
examples/caller-staging.yml                idem, para staging
tests/                                     testes (stdlib)
```

## Adotar um repositório

1. Uma entrada em `plugins/org-review/config.toml`:
   ```toml
   [[repos]]
   name = "minha-org/greenn-back"
   team = "techfin"
   base_branches = ["main"]        # sem isso vale o padrão (staging)
   ```
2. Copie `examples/caller-main.yml` (ou `caller-staging.yml`) para `.github/workflows/org-review.yml` no repo.
   A branch do `on.pull_request.branches` e o `base_branches` do config precisam bater.
3. Secrets da organização liberados para o repo: `ORG_REVIEW_ANTHROPIC_API_KEY` (workspace dedicado no Console),
   `ORG_REVIEW_CONTEXT_TOKEN` (leitura neste repo), e opcionais `ORG_REVIEW_HUB_TOKEN` e `ORG_REVIEW_CLICKUP_TOKEN`.
4. Este repositório precisa estar com **Actions > Access** liberado para os repositórios da organização
   (workflow reutilizável de repo privado).

Para `auto_approve = true`, o repo precisa permitir que o GitHub Actions aprove PRs
(Settings > Actions > General > "Allow GitHub Actions to create and approve pull requests").

## Como funciona um review no CI

1. **Gatilho**: todo PR/push para a branch alvo, ou o comentário exato `/review` (de membro da org).
   Time com `trigger = "comando"` só revisa com `/review`.
2. **Plano** (`review_context.py plan`): pula com motivo quando não cabe (repo fora do config, base fora do escopo,
   draft, só teste/lockfile, diff grande, já revisado nesse commit, nada novo desde o último review, orçamento do
   time no hub). Escolhe o tier pelo tamanho; arquivo de risco e repo PCI só sobem o tier. Depois do primeiro
   review, faz **re-review incremental** (só o que mudou desde o commit revisado, só `BLOQUEIA` novo, sem repetir
   comentário). Junta as regras aplicáveis, a memória de descartes do hub e a tarefa do ClickUp linkada no PR.
3. **Review**: tier `small` roda a revisão **rápida** (um agente, todas as lentes); os demais, a **completa**
   (lentes em subagents + contraditório por finding). Saída validada pelo schema.
4. **Publicação** (`publish.py`): valida cada linha contra o diff (fora dele, usa a linha comentável mais próxima
   ou vira item geral), barra segredo, neutraliza @menções, limita a 25 inline e posta **um** review agrupado por
   quando corrigir. Pré-existente não vira comentário. Envia o resultado ao hub.

Respostas a `/review` quando não há o que revisar: "Já revisado nesse commit", "Nada novo...", etc.

## Uso local (dev)

```text
/plugin marketplace add minha-org/review-context
/plugin install org-review@review-context
/org-review:review-pr            # base pelo config do repo
/org-review:review-pr staging    # base explícita
```

Precisa de Python 3.11+ e da base atualizada (`git fetch origin <base>`). O relatório sai no chat, agrupado por
quando corrigir. Para trazer a memória de descartes do hub, exporte `ORG_REVIEW_HUB_URL` e `ORG_REVIEW_HUB_TOKEN`.

## Escrever uma regra

Todas as regras são da organização e ficam juntas em `rules/<id>.md`. Não há regra por time: uma regra que só
faz sentido numa parte do produto (checkout, repasse, domínio do greenn-back) usa `repos` e `paths` para dizer
onde vale. Sem `repos` e `paths`, vale em todo PR.

```markdown
---
title: Valor monetário em float
severity: BLOQUEIA            # BLOQUEIA | AJUSTA
repos: greenn-back, gateway   # opcional: só nesses repos
paths: src/*, app/*           # opcional: só se o PR mexe nesses caminhos (fnmatch, "*" casa "/")
reference: eng-docs/dinheiro.md §2
active: true
---
O que reportar, o que não reportar e como sugerir a correção.
```

O id é o nome do arquivo (ex.: `idempotencia-repasse`) e aparece nas métricas do hub. Use um prefixo quando
ajudar a achar (ex.: `checkout-...`, `repasse-...`).
Regra técnica que já existe nos docs de engenharia é citada em `reference`, não copiada. Toda regra entra por PR
com aprovação dos donos do `review-context` (CODEOWNERS).

## Classificação dos achados

| Campo | Valores |
|---|---|
| quando corrigir | ⛔ `corrigir_agora` · ⏭️ `proxima_parte` · 🏕️ `oportunidade` · 🧾 `debito_tecnico` |
| severidade | `BLOQUEIA` · `AJUSTA` |
| origem | `introduzido` · `pre_existente` (só relatório/painel) |
| lente | `negocio` · `seguranca` · `arquitetura` · `acoplamento` · `excesso` · `testes` · `engdocs` · `regras` |

## Testes

```bash
python3 -m unittest discover -s tests -t .
```

## De onde vieram as ideias

- **pr-reviewer (Paulo)**: regras versionadas com frontmatter, tiers por tamanho/risco/PCI, re-review incremental,
  "não repita" com comentários anteriores, validação de linha contra o diff, segredo e menções, um único review,
  respostas curtas ao comando, estilo de comentário de colega.
- **Painel Tech Lead (Hugo)**: classificação por quando corrigir, contraditório por finding com lista fechada de
  defesas, `customer_impact`/`evidence`/`counterpoint`, lentes de acoplamento, excesso de engenharia e eng-docs,
  promessa x entrega contra o ClickUp, memória de descartes, revisão rápida x completa, âncora na linha mais próxima.
