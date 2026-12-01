# Proposta: review automático de PRs com Claude, com métricas próprias

> Documento para discussão entre techleads. Status: **proposta**, aguardando aprovação para um piloto.

## Problema

- O review humano é o gargalo do fluxo de entrega, e bugs de integridade de dados (dinheiro, repasses,
  idempotência) ainda passam porque o revisor está olhando muitos PRs.
- Ferramentas SaaS de review automático (CodeRabbit e similares) resolvem parte disso, mas:
  o código sai para mais um fornecedor, as regras da casa ficam presas na ferramenta e **não temos os dados**
  para saber se o bot está ajudando ou só fazendo ruído.

## Proposta

Usar a action oficial da Anthropic (`anthropics/claude-code-action`) num **workflow reutilizável central**,
alimentada por um **repositório de learnings** da organização, e guardar todas as métricas numa **VM com SQLite**
(com backup contínuo) e painel no Metabase.

```mermaid
flowchart LR
    PR[PR aberto / push] --> WF[Workflow reutilizável<br/>claude-review-bot]
    L[(repo review-learnings<br/>REVIEW.md + learnings/)] -->|checkout| WF
    WF --> C[Claude Code<br/>workspace dedicado]
    C -->|comentários inline<br/>com marcador| PR
    C -->|findings JSON + custo| API[API de ingestão<br/>VM]
    API --> DB[(SQLite WAL)]
    COL[Coletor agendado] -->|reações, threads,<br/>estado do PR| GH[API GitHub]
    COL -->|custo faturado| ANT[Anthropic<br/>Usage & Cost API]
    COL --> DB
    DB --> MB[Metabase<br/>painel]
    DB --> LS[Litestream] --> S3[(bucket de backup)]
    DB --> REP[Relatório semanal<br/>de learnings] -->|techlead abre PR| L
```

### Por que não construir um serviço próprio do zero

A action já resolve o que é difícil e arriscado: checkout seguro, recusa de PRs de fork, restrição de comandos
em PRs de quem não tem escrita, comentários inline, saída estruturada validada por schema e token do GitHub
com escopo do job. O que construímos é só o que nenhuma ferramenta nos dá: **contexto da casa e medição**.

### Por que VM + SQLite e não Datadog

A retenção do Datadog (~15 dias) não serve para acompanhar tendência de precisão e custo ao longo de meses.
O volume é pequeno (milhares de linhas/mês): SQLite em modo WAL com Litestream (backup contínuo em bucket)
é suficiente, barato e fácil de consultar com SQL. Se crescer, a migração para Postgres é direta.

## Como o bot aprende (sem treinar modelo)

1. Cada comentário do bot tem um marcador invisível (`<!-- review-bot run=... id=F3 -->`).
2. O coletor lê 👍/👎, respostas, thread resolvida e se o código daquele ponto mudou depois.
3. O relatório semanal mostra o que foi rejeitado com frequência e o que pegou bug de verdade.
4. Um techlead transforma isso em learning (PR no `review-learnings`), outro aprova.
5. O próximo review já lê a regra nova. O painel mostra se a precisão subiu.

**Nada muda sozinho**: o bot não edita regras, só sugere com dados.

## O que medimos

| Pergunta | Métrica |
|---|---|
| O bot é útil ou ruído? | **Precisão** = aceitos / (aceitos + rejeitados + descartados + ignorados), por semana e repo |
| Onde ele erra? | Desfecho por categoria e severidade |
| Quanto custa? | Custo por execução e por PR (do Claude Code) + custo faturado por dia (API da Anthropic) |
| Os learnings funcionam? | Aceitos/rejeitados por arquivo de learning citado |
| Pega coisa grave? | Findings `critical`/`high` aceitos |

Definição exata de cada desfecho: [metricas.md](metricas.md).

## Conta e segurança

- **Conta isolada**: workspace dedicado no Console da Anthropic da organização, com API key própria,
  **limite de gasto mensal** e rate limit separado. Nenhuma assinatura pessoal envolvida.
  Opcional: Workload Identity Federation (a action troca o token OIDC do GitHub por um token
  de curta duração, sem nenhuma key guardada no GitHub).
- **Dados**: a API comercial da Anthropic não usa os dados para treino. Validar com compliance a
  política de retenção antes do piloto.
- **Prompt injection**: diff, título e comentários do PR são tratados como dado, não instrução
  (está no prompt), e o Claude só tem ferramentas de leitura + comentar no PR. Não pode fazer push, não
  tem secrets de produção e não roda o código do PR.
- **PRs de fork**: ignorados (padrão da action).
- **VM**: só a API de ingestão é pública (TLS, bearer token). Metabase acessível apenas por túnel/VPN.
  O token do coletor é só leitura.

## Custo (estimativa, a confirmar no piloto)

Preço do Claude Opus 5.5: US$ 4 por milhão de tokens de entrada, US$ 20 de saída e US$ 0,20 para leitura de cache.
Um review lê o diff, alguns arquivos ao redor e os learnings, e boa parte da entrada repetida entre turnos
sai como leitura de cache. **Hipótese** para um PR médio: US$ 0,30 a US$ 1,50 por execução.

Fórmula para o orçamento: `PRs/mês × execuções por PR (pushes) × custo médio`.
Ex.: 300 PRs × 2 execuções × US$ 0,70 ≈ **US$ 420/mês**. O piloto mede o valor real desde o primeiro dia,
e o limite de gasto do workspace impede surpresa. Alavancas se ficar caro: Sonnet 5.5 (metade do preço) em
repositórios de baixo risco, revisar só no `ready_for_review`, filtro por caminho.

VM: uma instância pequena (2 vCPU, 2–4 GB por causa do Metabase) + bucket de backup.

## Plano de rollout

| Fase | Duração | Escopo | Critério para avançar |
|---|---|---|---|
| 0. Piloto | 2–3 semanas | 2 repositórios, times voluntários | Precisão ≥ 60%, custo/PR dentro do orçamento, sem reclamação de ruído |
| 1. Expansão | 1 mês | Repositórios críticos de pagamento | Precisão estável, ≥ 1 bug `high` evitado por semana |
| 2. Padrão | — | Todos os repositórios ativos | Revisão trimestral de custo e learnings |

O review do bot **não bloqueia merge** em nenhuma fase. É um revisor a mais, não um gate.

## Decisões pedidas aos techleads

1. Aprovar o piloto e escolher os 2 repositórios.
2. Quem são os donos do `review-learnings` (aprovam PRs de regras)?
3. Limite de gasto mensal do workspace no piloto.
4. Ok de compliance/segurança para enviar código à API da Anthropic.
5. Onde fica a VM (provedor/conta) e o bucket de backup.

## Alternativas consideradas

| Alternativa | Por que não agora |
|---|---|
| CodeRabbit / SaaS similar | Mais um fornecedor com acesso ao código; regras e dados presos na ferramenta |
| Serviço próprio com Claude Agent SDK + webhooks | Mais código para manter (fila, sandbox, GitHub App); a action já cobre. Fica como evolução se precisarmos de GitLab/Bitbucket ou contexto de outros sistemas |
| Métricas no Datadog | Retenção curta (~15 dias) |
| Postgres em vez de SQLite | Desnecessário no volume atual; migração simples se crescer |
