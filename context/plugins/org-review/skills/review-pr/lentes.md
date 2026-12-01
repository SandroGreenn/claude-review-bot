# Lentes

Cada lente olha o código **novo ou alterado** no escopo, lendo o arquivo inteiro e quem usa o símbolo quando
precisar. Código antigo fora do diff não é precedente: linha nova que copia um padrão errado continua errada.
Problema pré-existente **no trecho tocado** pode virar finding com `origin = pre_existente` (sempre `AJUSTA`,
`timing = debito_tecnico`); fora do trecho tocado, ignore.

## negocio
Correção da regra de negócio: cálculo (dinheiro em centavos, arredondamento uma vez no total, sobra de centavos),
estados e transições, condição invertida, caso de borda (vazio, nulo, zero, negativo, fuso), idempotência de
cobrança/estorno/repasse, transação de banco incompleta, retry que duplica efeito, erro de serviço externo tratado
como sucesso, exceção engolida. Diga o cenário concreto de falha e o impacto no cliente.

## seguranca
Autorização ausente ou errada em endpoint, IDOR, dado sensível em log/erro/evento (cartão, documento, token,
senha), SQL/comando montado por concatenação, segredo no código, webhook sem validação de assinatura, upload sem
validação, CORS/headers frouxos, dependência nova com risco conhecido.

## regras
Aplique cada regra do contexto ao código novo ou alterado. Violação = finding com a severidade da regra,
`source = regras`, `rule = <id>`. Na dúvida, não reporte. Regra que diz o que **não** comentar também vale para
todas as outras lentes.

## arquitetura
Camada errada (regra de negócio em controller/view, acesso a banco fora do repositório/model), dependência na
direção errada, módulo ou pasta nova sem justificativa, quebra de padrão estabelecido do repo, efeito colateral
escondido, transação ou fila no lugar errado.

## acoplamento
Para cada símbolo público tocado (função/classe exportada, DTO, rota, payload, coluna, job, evento, config),
procure no repositório inteiro quem depende dele (aferente) e o que ele passou a usar (eferente). Reporte premissa
quebrada em quem chama (campo renomeado, nulabilidade, tipo, default, exceção, efeito colateral). Chamador fora do
diff que precisava mudar indica PR incompleto. Diga `Acoplamento aferente:` ou `eferente:` no começo da análise.

## excesso
Excesso de engenharia, sempre com o corte concreto: código morto ou flexibilidade sem uso (`delete`), utilitário
escrito à mão que a linguagem/framework já tem (`stdlib`), dependência nova para o que a plataforma faz (`native`),
interface com uma implementação, factory de um produto, camada com um chamador (`yagni`), mesma lógica em muito
mais linhas (`shrink`). Antes de propor remoção, conte os usos reais com grep. Estrutura exigida pelos docs do repo
não é excesso. Default `AJUSTA` + `oportunidade`.

## testes
O comportamento novo ou alterado está coberto? Leia os testes (mesmo os ignorados). Reporte lógica crítica sem
teste, teste que não falharia se a mudança fosse revertida, mock que esconde o comportamento testado, caso de
borda óbvio sem cobertura. Não peça teste para configuração, texto ou asset.

## engdocs
Só se o contexto listar docs de engenharia do repo: leia as seções relevantes para os arquivos alterados e reporte
divergência concreta (padrão de camada, nomenclatura de domínio, contrato de API, estratégia de testes), citando
`doc:seção` na análise. Sem docs listados, pule a lente.
