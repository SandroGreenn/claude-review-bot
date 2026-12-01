# claude-review-bot

Review automático de pull requests com Claude para **todos os times de TI**: roda no GitHub Actions, usa as
regras de cada time versionadas num repositório e guarda métricas de qualidade e custo num hub com painel.
O mesmo contexto roda na máquina do dev como plugin do Claude Code.

Junta as ideias de duas ferramentas locais de techleads (o **pr-reviewer** do Paulo e o **Painel Tech Lead**
do Hugo) num serviço da organização.

> Comece por **[docs/proposta.md](docs/proposta.md)**: o problema, a arquitetura, o que veio de cada ferramenta,
> custos, segurança, rollout e as decisões pendentes.

## Peças

| Pasta | O que é | Vira |
|---|---|---|
| [`context/`](context/) | Plugin `org-review` (skill de review, lentes, contraditório, regras da organização, `config.toml`), scripts `plan`/`publish` e o **workflow reutilizável** | repo privado `minha-org/review-context` |
| [`hub/`](hub/) | API de ingestão, coletor de sinais (GitHub + Claude Haiku), métricas em SQLite e **painel web** | serviço na VM |
| [`deploy/`](deploy/) | docker-compose da VM: hub, coletor, oauth2-proxy (login GitHub), Caddy (TLS), Litestream (backup) | — |
| [`docs/`](docs/) | [proposta](docs/proposta.md), [contrato entre as peças](docs/contrato.md), [métricas](docs/metricas.md) | — |

## Fluxo

1. Um PR é aberto para a branch alvo do repo (ex.: `main` no greenn-back e no greenn-adm, `staging` nos demais),
   ou alguém comenta `/review`.
2. O workflow lê o `config.toml` e decide se revisa. Escolhe o tier (modelo, effort e teto de custo), o escopo
   (review completo ou só os commits novos), as regras que valem para aquele repo e arquivos, e a memória de descartes. Também busca a tarefa
   do ClickUp quando houver.
3. O Claude Code revisa só com ferramentas de leitura, passando pelas lentes e pelo contraditório, e devolve um
   JSON validado.
4. O `publish.py` publica **um** review agrupado por quando corrigir e envia as métricas ao hub (opcional).
5. O coletor do hub acompanha o que aconteceu com cada comentário (código corrigido, resposta do dev, 👍/👎) e o
   painel mostra a taxa de acerto por time, lente, regra e modelo.

## Começo rápido

- **Adotar num repositório:** [context/README.md](context/README.md)
- **Subir o hub:** [hub/README.md](hub/README.md) e [`deploy/`](deploy/)
- **Dev rodando localmente:** `/plugin marketplace add minha-org/review-context`, depois
  `/plugin install org-review@review-context` e `/org-review:review-pr`

## Testes

```bash
cd context && python3 -m unittest discover -s tests -t .      # contexto: só stdlib
cd hub && pip install -e '.[dev]' && pytest -q                # hub
pytest -q tests                                               # integração contexto x hub (na raiz)
```
