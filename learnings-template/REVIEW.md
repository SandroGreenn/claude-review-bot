# Regras de review da organização

## O que procurar (em ordem de prioridade)

1. **Dinheiro e integridade de dados**: arredondamento, conversão de moeda, valores em centavos vs. reais,
   soma de float, idempotência de cobranças, estornos e repasses, transações de banco incompletas.
2. **Segurança**: autorização ausente em endpoint, dados sensíveis em log (documento, cartão, token),
   SQL montado com concatenação, segredo no código, validação de entrada de webhook (assinatura).
3. **Concorrência e filas**: jobs não idempotentes, retry que duplica efeito, lock ausente em saldo.
4. **Tratamento de erro**: exceção engolida, erro de gateway externo tratado como sucesso, timeout sem retry.
5. **Testes**: lógica de dinheiro ou regra de negócio nova sem teste.

## O que NÃO comentar

- Estilo, formatação, nomes, ordem de imports: os linters cobrem.
- Sugestões de refatoração sem um defeito concreto.
- "Considere adicionar comentário/documentação".
- Código que não foi alterado no PR, a menos que a mudança o quebre.

## Tom

Português, direto, com o cenário concreto de falha e a correção sugerida. Sem elogios genéricos.
