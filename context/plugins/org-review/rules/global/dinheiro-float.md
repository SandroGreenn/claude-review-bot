---
title: Valor monetário em float ou arredondado antes da soma
severity: BLOQUEIA
reference: eng-docs de dinheiro (centavos inteiros)
---
Valor monetário trafega em **centavos (inteiro)** ou num tipo decimal exato. Converter para decimal só na borda (exibição, resposta de API).

Reporte no código novo ou alterado:
- `float`/`double`/`Number` em cálculo de valor, taxa, juros, split, repasse, estorno ou saldo;
- arredondamento de parcelas **antes** de somar (a soma dos repasses fica diferente do total cobrado);
- divisão de um valor em N partes sem destino para a sobra de centavos.

Não reporte formatação para exibição nem valor que só é lido de volta para tela.

No comentário, diga onde arredondar (uma vez, no total) ou para onde vai a sobra (ex.: primeira parcela).
