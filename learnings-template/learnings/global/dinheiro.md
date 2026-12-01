# Valores monetários

**Escopo:** todos os repositórios.

- Valores monetários trafegam em **centavos (inteiro)**. Converter para decimal só na borda (exibição).
  Comentar quando aparecer `float` em cálculo de valor, taxa ou repasse.
- Arredondar **uma vez, no final** do cálculo. Arredondar parcelas antes de somar gera diferença de centavos
  entre o total cobrado e a soma dos repasses.
- Ao dividir um valor em N partes, a sobra de centavos precisa ir para alguma parte (ex.: a primeira).
  Comentar quando a soma das partes puder ser diferente do total.

**Exemplo que já pegou bug real:** split de comissão calculado com `round(valor * pct, 2)` por recebedor,
somando 1 centavo a menos que o total.
