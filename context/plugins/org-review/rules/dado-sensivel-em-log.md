---
title: Dado sensível em log ou resposta de erro
severity: BLOQUEIA
---
Reporte log, exceção, mensagem de erro ou payload de evento novo que inclua: número de cartão (PAN), CVV, documento (CPF/CNPJ) completo, senha, token, chave de API, dados bancários completos ou o request/response inteiro de gateway de pagamento.

Aceito: id interno, últimos 4 dígitos, documento mascarado, hash.

No comentário, diga qual campo vazou e sugira mascarar ou logar só o id.
