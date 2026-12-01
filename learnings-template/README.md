# review-learnings (template)

Copie esta pasta para um repositório **privado** da organização (ex.: `minha-org/review-learnings`).
O workflow de review faz checkout dele em `.review-context/` a cada execução.

```
REVIEW.md                 # regras gerais: o que importa e o que NÃO comentar
learnings/
  global/                 # vale para todos os repositórios
    *.md
  <nome-do-repo>/         # vale só para aquele repositório (nome sem a org)
    *.md
```

## Como um learning nasce

1. O relatório semanal (`python -m reviewbot.learnings`) mostra categorias rejeitadas com frequência
   e acertos de alta severidade.
2. Um techlead escreve ou ajusta um arquivo aqui e abre PR.
3. Outro techlead aprova. A partir do merge, todo review passa a usar a regra.

O bot **nunca** altera este repositório sozinho.

## Formato sugerido de um learning

Curto, com escopo claro e um exemplo. O Claude cita o arquivo em `learning_refs` quando ele embasa
um finding, e o painel mostra quantos findings de cada learning foram aceitos ou rejeitados.
