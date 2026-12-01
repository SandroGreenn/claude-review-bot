---
title: Pasta em Domain que não é um domínio de verdade
severity: BLOQUEIA
repos: greenn-back
paths: src/domain/*, src/Domain/*
reference: eng-docs architecture/domain-map.md; architecture/module-structure.md
---
Pasta nova em `src/domain/` só é aceita se for um domínio de fato: dona de pelo menos uma tabela (aggregate root em `Models/`), com regra de negócio própria e encaixada num dos bounded contexts do mapa de domínios.

Reporte toda pasta nova em `src/domain/` quando:
- não tem `Models/` nem é dona de tabela (só Actions/Services/DTOs em volta de dado de outro domínio);
- é dado de referência ou valor (`Country`, `Currency`, `Bank`): vira Enum, ValueObject ou config;
- é papel, entidade filha ou pivot de um aggregate (`*Has*`): vai para `Models/` do aggregate root;
- é fornecedor ou integração: vira ACL dentro do domínio que consome;
- é tela, canal, relatório ou tecnologia: é camada de entrada ou leitura, não domínio;
- coordena vários domínios sem dado próprio: vai para `src/orchestrators/`.

Pastas legadas que já caem nesses casos não servem de precedente. No comentário, diga em qual domínio o código deveria morar e em que forma.
