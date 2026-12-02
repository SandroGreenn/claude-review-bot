# Métricas

Definições formais no [contrato, seções 7 e 8](contrato.md#7-desfecho-de-um-finding-publicado-hub). Este documento
explica de onde vem cada número do painel e as limitações que o time precisa conhecer.

## De onde vem cada dado

| Dado | Fonte | Quando |
|---|---|---|
| Custo, tokens, duração, turnos | arquivo de execução do Claude Code no CI | fim do review |
| Findings (severidade, quando corrigir, lente, regra, evidência, contraditório) | saída estruturada validada por schema | fim do review |
| Execuções puladas e o motivo | `publish.py --skip` | na hora |
| Código corrigido perto da linha / arquivo citado mudou | API compare do GitHub, entre o commit revisado e o head atual | coletor (padrão: a cada 30 min) |
| Resposta do dev (acatou / contestou / neutro) | respostas da thread classificadas por Claude Haiku 5.5 | coletor |
| 👍 / 👎, thread resolvida, estado do PR | API do GitHub (o GitHub não manda webhook de reação) | coletor |
| Custo faturado por dia | Anthropic Usage & Cost API (Admin key, só na VM) | coletor, com 4h a 24h de atraso |
| Times, repos, regras | repo `review-context`, sincronizado pelo hub | coletor |

**Hub fora do ar:** o CI publica normalmente. O coletor acha depois os reviews que não chegaram, pelos
marcadores nos comentários (`<!-- org-review run=... id=C1 sev=... tim=... src=... rule=... team=... -->`), e
reconstrói os findings. Só o custo daquela execução fica sem registro, e o painel marca a execução como
"recuperada do GitHub".

## Desfecho de cada comentário

| Desfecho | Quando |
|---|---|
| **Acerto** | código mudou a até 3 linhas, arquivo citado mudou, dev acatou na thread, ou mais 👍 que 👎 |
| **Erro (contestado)** | dev contestou na thread ou mais 👎 que 👍 |
| **Erro (ignorado)** | PR fechou ou 21 dias passaram sem nenhum sinal |
| **Aguardando** | ainda sem sinal, PR aberto |

**Taxa de acerto** = acertos / (acertos + contestados + ignorados). Grupos com menos de 5 julgados ficam recolhidos.

Limitações, para o time combinar:
- "Código mudou perto da linha" também pega mudança não relacionada no mesmo trecho e superestima um pouco o acerto.
- "Ignorado" conta como erro. No piloto, combinar que o time **reage com 👍/👎** ou responde nos comentários do bot.
- Itens gerais (no corpo do review) não têm thread nem reação no GitHub. Eles só recebem "arquivo citado mudou" e "ignorado".
- Achados pré-existentes não vão para o PR e não entram na taxa; aparecem no detalhe da execução.

## Painel

| Aba | Para quê |
|---|---|
| Visão geral | execuções postadas, puladas e com falha, custo, comentários e taxa de acerto, por time e com orçamento |
| Qualidade | taxa por semana, lente, quando corrigir, severidade, regra, modelo, repo e time; card **Precisa de atenção** (lente ou regra com erro subindo 20+ pontos contra as 4 semanas anteriores, lente que sumiu, dev que recebeu o mesmo tipo 3+ vezes em 14 dias) |
| Devs | **o que mais volta nos reviews** (tipos de apontamento por frequência, em barras, separando o que o dev contestou) e **o que volta para cada dev** (matriz dev × tipo). Clicando no dev: PRs revisados, procedentes por PR contra a média, tipos que voltam para ele com "N× a média", evolução por semana, todos os apontamentos com link e um **resumo pronto para o feedback** |
| Uso | custo por time x orçamento, por modelo e tier, devs, repos, custo diário estimado x faturado, motivos de skip |
| Regras | regras sincronizadas com comentários e taxa de acerto de cada uma; **Propor regra** gera o arquivo e abre o GitHub para o PR no `review-context` |
| Execuções | histórico e detalhe: resumo, promessa x entrega, findings por quando corrigir, desfecho, resposta do dev, evidência e contraditório |
| Memória | motivos de descarte por repo; os que se repetem viram candidatos a regra |

## Visão por dev

Autor do PR = dev responsável. "Tipo" é a regra citada no comentário ou, quando não há regra, a lente que achou.
Conta como **procedente** todo apontamento publicado que o dev não contestou (acerto, ignorado ou aguardando):
o que foi contestado é erro do bot, não do dev. Pré-existentes não entram, nem PRs de bots.

A comparação "N× a média" divide a frequência por PR do dev pela de todos os devs no mesmo período e time, para PR
pequeno e PR grande pesarem igual. Dev com menos de 3 PRs no período aparece apagado.

Combinar com o time antes do piloto: a visão serve para feedback e mentoria. Usar como ranking de desempenho
incentiva PR menor só para fugir do review e contestação de comentário válido.

## Relatório semanal

```bash
docker compose exec hub-collector python -m reviewhub.learnings --days 30 > relatorio.md
```

Lista o ruído por repo × lente/regra, os acertos de alta severidade, o desempenho de cada regra e as memórias de
descarte que se repetem (com link para criar a regra no `review-context`).
