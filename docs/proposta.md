# Proposta: review automático de PRs com Claude para todos os times de TI

> Documento para discussão entre techleads. Status: **proposta**, aguardando aprovação para um piloto.

## Ponto de partida

Dois techleads já resolveram o problema para o próprio time, cada um com uma ferramenta local:

| | **pr-reviewer** (Paulo) | **Painel Tech Lead** (Hugo) |
|---|---|---|
| Como dispara | comentário `@parizpaulo review` no PR, daemon por polling | o techlead cola a URL do PR no painel |
| Onde roda | máquina do Paulo (`claude -p` + `gh`) | máquina de cada techlead (Next.js + `claude`) |
| Destaques | tiers de modelo por tamanho/risco, re-review incremental, regras do time versionadas, sinais de qualidade (código corrigido perto da linha, resposta do dev classificada), abas Uso/Qualidade/Regras | etapas em paralelo (qualidade, código, acoplamento, excesso de engenharia, testes, eng-docs), contraditório por finding, **quando corrigir**, memória de descartes, promessa x entrega contra o ClickUp |
| Limite para escalar | depende da máquina e das contas pessoais de uma pessoa; regras e métricas de um time só | cada techlead roda a sua instância; nada é compartilhado entre times |

Os dois provaram que funciona. Esta proposta junta o melhor dos dois num **serviço da organização**:
qualquer time adota com uma linha de configuração, a execução não depende da máquina de ninguém e as métricas
são comparáveis entre times.

## Arquitetura: execução no CI, controle e métricas no hub

```mermaid
flowchart LR
    subgraph repo["Repositório de qualquer time"]
      PR[PR para main/staging<br/>ou comentário /review]
    end
    subgraph ctx["review-context (repo privado da org)"]
      CFG[config.toml<br/>times, repos, tiers, limites]
      RUL[rules/: regras da org<br/>repos/paths por parte do produto]
      SK[skill org-review:review-pr<br/>lentes + contraditório]
      WF[workflow reutilizável]
    end
    PR --> WF
    WF -->|plan: time, tier, escopo,<br/>regras, memória, ClickUp| CL[Claude Code<br/>só leitura, runner efêmero]
    SK --> CL
    CL -->|JSON validado| PUB[publish.py<br/>valida linhas, segredo, menções]
    PUB -->|1 review com comentários| PR
    PUB -.->|métricas, best-effort| HUB
    DEV[Dev na própria máquina] -->|/org-review:review-pr| SK
    subgraph vm["Hub (VM)"]
      HUB[API + SQLite] --> PAINEL[Painel: Visão geral, Qualidade, Devs,<br/>Uso, Regras, Execuções, Memória]
      COL[Coletor: sinais, Haiku,<br/>backfill, custo] --> HUB
    end
    COL -->|lê comentários, threads,<br/>reações, compare| PR
    HUB -.->|preflight orçamento<br/>memória de descartes| WF
    ctx -->|sync| HUB
```

**Três decisões de desenho**

1. **O review não depende do hub.** O CI revisa e publica mesmo com a VM fora do ar. Cada comentário publicado
   leva um marcador invisível com time, lente, severidade e regra, e o hub reconstrói os dados direto do GitHub
   quando a ingestão falha. A VM nunca guarda código: só findings e métricas.
2. **O mesmo contexto no CI e na máquina do dev.** Regras, lentes e config vivem no repo `review-context`, que é
   também um plugin do Claude Code. O dev roda `/org-review:review-pr` antes de abrir o PR e recebe o mesmo
   review, com as mesmas regras.
3. **Genérico por configuração.** Times, repositórios, branch alvo, tiers e orçamento ficam no `config.toml`.
   Adotar um repo = 1 entrada no config + 1 arquivo de workflow. Exemplo: `greenn-back` e `greenn-adm` revisam
   PRs para `main`, e os demais para `staging`.

## O que veio de cada um

| Ideia | Origem | Como ficou |
|---|---|---|
| Tiers de modelo por tamanho, arquivo de risco e repo PCI (nunca desce) | Paulo | `[[tiers]]` e `[selection]` no config; calibrar com o custo medido no piloto |
| Re-review incremental (`último SHA..head`), "não repita" os comentários anteriores, skip "já revisado" e "nada novo" | Paulo | o `plan` descobre o último review do bot pelo próprio GitHub, sem depender do hub |
| Regras do time versionadas com `severity`, `repos`, `paths`, `reference` | Paulo | `rules/`, uma regra = um arquivo, mudança via PR. Sem regra por time: todas são da organização, e `repos`/`paths` limitam a regra a uma parte do produto |
| Sinais de qualidade: código corrigido perto da linha, arquivo citado mudou, resposta do dev classificada por Haiku | Paulo | coletor do hub, sem clone (API compare do GitHub) |
| Abas Uso / Qualidade / Regras, "precisa de atenção" (lente piorando, lente que sumiu, dev repetindo erro) | Paulo | painel do hub, com filtro por time |
| Publicação segura: valida linha no diff, segredo na saída bloqueia, `@menção` neutralizada, teto de inline, fallback 422 | Paulo + Hugo | `publish.py` |
| **Quando corrigir**: corrigir agora / próxima parte / oportunidade / débito técnico | Hugo | campo `timing` em todo finding; o review no PR vem agrupado assim |
| Contraditório: cada finding enfrenta um agente que tenta derrubá-lo no código | Hugo (e "contraditório" da skill do Paulo) | etapa obrigatória do modo completo; o contra-argumento fica registrado no finding |
| Lentes: negócio, segurança, arquitetura, acoplamento, excesso de engenharia, testes, eng-docs | Hugo | `skills/review-pr/lentes.md` |
| Memória de descartes: o motivo de um "não se aplica" volta no próximo review do repo | Hugo | resposta contestada ou 👎 vira memória no hub; 3+ repetições viram candidata a regra |
| Promessa x entrega contra a tarefa do ClickUp | Hugo | opcional, com o token do ClickUp no CI |
| Revisão rápida para PR pequeno | Hugo | tier `small` roda em modo `rapida` (um agente, todas as lentes) |
| Pré-existente separado do introduzido | Hugo | `origin`; pré-existente vai para o relatório e o painel, não para o PR |
| Visão por dev: o que mais volta nos reviews e para quem, com resumo pronto para o feedback | novo | aba Devs do painel: tipos por frequência, matriz dev × tipo e visão individual comparada à média |

Não entrou no MVP, mas fica no radar: PRs irmãs da mesma tarefa, grafo de acoplamento (graphify), teste de
mutação (executa código do PR, exige sandbox próprio), curadoria antes de publicar, link de review compartilhado
e criação de PRs a partir do ClickUp.

## Conta e segurança

- **Conta da organização, não pessoal.** As duas ferramentas atuais rodam com a assinatura de quem as usa. Num
  serviço para todos os times, isso precisa ser uma **API key de um workspace dedicado** no Console da Anthropic,
  com limite de gasto mensal. Opcional: Workload Identity Federation (o CI troca o token OIDC do GitHub por um
  token curto, sem key guardada).
- **Claude só lê.** No CI ele tem `Read`, `Glob`, `Grep`, subagents e `git`/`gh` de leitura. Quem publica é o
  `publish.py`, com código determinístico, rodando de uma cópia fora do workspace.
- **Prompt injection.** Código, descrição, comentários, memória e tarefa do ClickUp entram como dado, nunca como
  instrução. PRs de fork não são revisados.
- **VM.** Painel atrás de login GitHub restrito à org (oauth2-proxy). Só `/v1/*` (ingestão, preflight, memória)
  passa sem login, protegido por bearer. A VM não guarda código, e os tokens dela são só leitura.
- **Dados.** A API comercial da Anthropic não treina com os dados. Validar a política de retenção com compliance
  antes do piloto, principalmente para os repos PCI.

## Custo

Referências reais dos dois projetos:
- Paulo calibrou tetos de **US$ 1,50 / 3 / 5 por review** (small / medium / large) com o histórico dele.
- Hugo mediu num PR do club-back: revisão rápida em 6,5 min por **US$ 2,63** (opus, effort medium) e completa
  em 11 a 14 min com 11 findings.

Preços atuais: Sonnet 5.5 a US$ 2 / 10 por milhão de tokens (entrada/saída) e Opus 5.5 a US$ 4 / 20.
O teto por execução (`--max-budget-usd` do tier) e o orçamento diário por time (preflight no hub) limitam o gasto.

Fórmula para o orçamento: `PRs/mês × execuções por PR × custo médio por tier`. Ex.: 600 PRs/mês na TI,
1,5 execução por PR, média de US$ 1,50 ≈ **US$ 1.350/mês**. O painel mostra o valor real por time desde o primeiro dia.

VM: uma instância pequena (2 vCPU, 2 GB) + bucket de backup. Runners do GitHub Actions: cerca de 10 a 20 min por review.

## Rollout

| Fase | Duração | Escopo | Critério para avançar |
|---|---|---|---|
| 0. Piloto | 3 semanas | 2 times (ex.: TechFin e mais um), 3–4 repos, regras migradas do pr-reviewer | Taxa de acerto ≥ 60%, custo dentro do orçamento, sem reclamação de ruído |
| 1. Expansão | 1 mês | Times voluntários, trazendo as regras das suas partes do produto para `rules/` | Taxa estável por time, regras novas entrando por PR |
| 2. Padrão | — | Todos os repos ativos | Revisão mensal de custo, tiers e regras no painel |

O review do bot **não bloqueia merge** (evento `COMMENT`). O auto-approve sem achados fica desligado até o time pedir.

## Decisões pedidas aos techleads

1. Aprovar o piloto e escolher os times/repos.
2. Donos do `review-context`: quem aprova PR de regra (CODEOWNERS; pode ser por prefixo de arquivo, ex.: `rules/checkout-*` com o techlead do checkout).
3. Gatilho por time: review automático em todo PR ou só com `/review`.
4. Orçamento diário por time no piloto.
5. Ok de compliance/segurança para enviar código à API da Anthropic (atenção a gateway e new-checkout, PCI).
6. Onde fica a VM e o bucket de backup.
7. Paulo e Hugo como co-mantenedores (as ideias são deles; o ideal é que as ferramentas locais e o serviço
   compartilhem as mesmas regras).
