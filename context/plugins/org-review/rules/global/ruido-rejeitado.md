---
title: Ruído que o time já rejeitou
severity: AJUSTA
---
Estes pontos foram rejeitados repetidamente pelos times. **Não comente** nenhum deles:

- estilo, formatação, nomes e ordem de imports (os linters cobrem);
- pedir `try/catch` em volta de chamada que já é tratada por um handler global de erros;
- type hints, docstrings ou comentários explicativos em código não alterado;
- pedir teste para mudança só de configuração, tradução, texto ou asset;
- sugestão de refatoração sem um defeito concreto ou corte de código claro.

Esta regra nunca gera finding; ela só diz o que deixar de fora.
