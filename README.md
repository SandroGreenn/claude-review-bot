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

## O painel

O hub mostra se o review está acertando, quanto custa e onde está fazendo ruído, por time, repositório, lente e
regra. Login com a conta GitHub da organização. As telas abaixo usam dados de exemplo
(`hub/web/?mock=1`).

![Visão geral: taxa de acerto, custo, execuções e desfecho dos comentários por time](docs/img/painel-visao-geral.png)

**Qualidade.** Taxa de acerto por semana, lente, quando corrigir, severidade, regra, modelo, repo e time. O card
"Precisa de atenção" aponta lente com erro subindo, regra que parou de aparecer e dev recebendo o mesmo tipo de
comentário várias vezes.

![Qualidade: desfecho por semana, taxa por lente, regra, modelo e repo, e o card Precisa de atenção](docs/img/painel-qualidade.png)

**Devs.** O que mais volta nos reviews e para quem: os tipos de apontamento por frequência (regra ou lente) e uma
matriz dev × tipo, com o autor do PR como responsável. Assim o techlead vê que um dev repete dinheiro em float e outro
repete falta de teste, e dá o feedback certo para cada um.

![Devs: tipos de apontamento por frequência e matriz dev × tipo](docs/img/painel-devs.png)

Clicando no dev: procedentes por PR contra a média, os tipos que voltam para ele ("3,5× a média"), a evolução por
semana, cada apontamento com link para o comentário e um resumo pronto para colar no 1:1.

![Visão individual: indicadores do dev, o que mais volta para ele comparado à média, evolução semanal e resumo para o feedback](docs/img/painel-dev-individual.png)

**Execuções.** Cada review com o resumo, a conferência com a tarefa do ClickUp (promessa x entrega) e os achados
agrupados por quando corrigir. Cada achado mostra o desfecho (acerto, contestado, ignorado), a resposta do dev, a
evidência e o contraditório.

![Detalhe de uma execução: resumo, promessa x entrega e achados por quando corrigir com o desfecho de cada um](docs/img/painel-execucao-detalhe.png)

<details>
<summary><b>Mais telas: Uso, Regras, lista de execuções, Memória e tema escuro</b></summary>

**Uso.** Custo por time contra o orçamento, estimado x faturado pela Anthropic, por modelo, tier, dev e repo, e
os motivos de execuções puladas.

![Uso: custo por time, custo diário estimado x faturado, por modelo e tier](docs/img/painel-uso.png)

**Regras.** As regras da organização, onde cada uma vale e a taxa de acerto dos comentários que a citaram.
"Propor regra" monta o arquivo e abre o PR no repositório de contexto.

![Regras: lista com severidade, onde vale, comentários e taxa de acerto](docs/img/painel-regras.png)

![Execuções: histórico com status, modo, modelo, comentários, custo e duração](docs/img/painel-execucoes.png)

**Memória de descartes.** O que o time contestou volta como dado nos próximos reviews do repo. O que se repete
vira candidata a regra com um clique.

![Memória: comentários contestados, motivo do time e botão Transformar em regra](docs/img/painel-memoria.png)

![Visão geral no tema escuro](docs/img/painel-visao-geral-escuro.png)

</details>

## Começo rápido

- **Adotar num repositório:** [context/README.md](context/README.md)
- **Subir o hub:** [hub/README.md](hub/README.md) e [`deploy/`](deploy/)
- **Ver o painel com dados de exemplo:** `cd hub/web && python3 -m http.server 8080` e abrir
  http://localhost:8080/?mock=1
- **Dev rodando localmente:** `/plugin marketplace add minha-org/review-context`, depois
  `/plugin install org-review@review-context` e `/org-review:review-pr`

## Testes

```bash
cd context && python3 -m unittest discover -s tests -t .      # contexto: só stdlib
cd hub && pip install -e '.[dev]' && pytest -q                # hub
pytest -q tests                                               # integração contexto x hub (na raiz)
```
