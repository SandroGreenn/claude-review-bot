# Learnings específicos de um repositório

Crie uma pasta com o nome do repositório (sem a org), ex.: `learnings/checkout/`, e coloque aqui
regras que só valem para ele: convenções de camada, integrações externas, armadilhas conhecidas.

Exemplo:

- Toda chamada ao gateway de pagamento passa pelo client com retry e idempotency key;
  comentar chamada HTTP direta ao gateway.
