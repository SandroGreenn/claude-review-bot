# Formato dos findings

## Classificação

| Campo | Valores | Como decidir |
|---|---|---|
| `severity` | `BLOQUEIA` · `AJUSTA` | BLOQUEIA = um techlead não aprovaria o merge (bug, perda de dado/dinheiro, falha de segurança, regra BLOQUEIA). O resto é AJUSTA. |
| `timing` | `corrigir_agora` · `proxima_parte` · `oportunidade` · `debito_tecnico` | Todo BLOQUEIA é `corrigir_agora`. `proxima_parte` só se a tarefa tem parte seguinte que cobre o ponto. `oportunidade` = não obrigatório, barato corrigir já. `debito_tecnico` = pré-existente que merece tarefa própria. |
| `origin` | `introduzido` · `pre_existente` | Pré-existente é sempre AJUSTA e não vira comentário no PR (fica no relatório e no painel). |
| `source` | `negocio` · `seguranca` · `arquitetura` · `acoplamento` · `excesso` · `testes` · `engdocs` · `regras` | A lente que achou. `rule` = id da regra só quando `source = regras`; senão `null`. |

Todo finding traz também `evidence` (trecho literal do código), `customer_impact` (o que acontece com o cliente ou
a operação, em uma frase) e `counterpoint` (a melhor defesa que o contraditório tentou e por que caiu). Esses três
**não** entram no texto do comentário.

## Texto do comentário (`body`)

- No máximo 2 frases curtas (~200 caracteres), tom direto de colega: o problema e, quando fizer sentido, a correção.
  Ex.: "Isso aqui pode dar null se a API falhar, vale um guard."
- Sem introdução, elogio, resumo, etiqueta de severidade ou referência a regra/doc no texto.
- Bloco ` ```suggestion ` só quando a correção é exata e cobre exatamente as linhas `start_line`..`line`.
- Em português.

## Âncora

- `comments`: arquivo e linha **do lado novo** do diff (`line`; `start_line` para trecho de várias linhas, senão `null`).
- `general`: o que não tem linha no diff (arquivo inteiro, PR incompleto, regra repetida em 3+ lugares listando
  os `arquivo:linha`).
- Nunca comente em arquivo da lista de ignorados.

## Restante

- `summary`: 1 a 3 frases sobre o PR e o risco.
- `delivery`: `entrega` · `parcial` · `diverge` · `sem_tarefa`, com o motivo em uma frase.
- `report_markdown`: relatório completo para auditoria: lentes que rodaram, findings com análise e evidência,
  refutados pelo contraditório (com a defesa), nits e o que ficou fora do escopo.
