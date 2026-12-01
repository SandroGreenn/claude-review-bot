---
title: Operação financeira sem idempotência
severity: BLOQUEIA
paths: *Payment*, *payment*, *Refund*, *Withdraw*, *Payout*, */Jobs/*, */Consumers/*
---
Job, consumer ou endpoint novo que cria cobrança, estorno, saque ou repasse precisa ser idempotente: reprocessar a mesma mensagem ou repetir a mesma requisição não pode duplicar o efeito.

Reporte quando o código novo:
- grava movimentação financeira sem chave de idempotência ou checagem de existência dentro da mesma transação;
- chama o gateway de pagamento sem idempotency key;
- tem retry automático (job com backoff, consumer com requeue) em volta de efeito não idempotente.

No comentário, diga qual chave usar (ex.: id da venda + tipo da operação) e onde checar.
