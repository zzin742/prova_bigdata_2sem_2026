# Decisões técnicas

Cada entrada segue os campos: **Problema**, **Escolha**, **Alternativas
consideradas**, **Por que a escolha**, **Limitações e riscos**, **O que mudaria
em outro cenário**. Números medidos sobre a amostra (seed 42) e sobre o dataset
em escala (5 mi de eventos), conforme `docs/analise.md`.

---

## Ambiente de execução (`Dockerfile`)
- **Problema:** a correção constrói a imagem a partir do meu `Dockerfile` e roda `./run.sh` sem rede; o ambiente precisa ter Python 3.10, JDK 17 e as versões fixas de `requirements.txt`.
- **Escolha:** `FROM python:3.10-slim-bookworm`; `openjdk-17-jre-headless` e `procps` via apt; `JAVA_HOME` resolvido por link simbólico (`/opt/java`) para funcionar em amd64 e arm64; `pip install -r requirements.txt` numa camada separada antes do `COPY` do código; `SPARK_LOCAL_IP=127.0.0.1`; `PYTHONHASHSEED=0`.
- **Alternativas consideradas:** (a) `python:3.10-slim` sem sufixo; (b) imagem `apache/spark-py` ou `eclipse-temurin:17` + Python compilado; (c) instalar Spark separado do `pyspark`.
- **Por que a escolha:** a tag `3.10-slim` já aponta para Debian trixie, que **não tem** o pacote OpenJDK 17 (só 21); bookworm tem. O `pyspark==3.5.1` do PyPI já traz os JARs do Spark, então não é preciso baixar Spark à parte. Só o JRE (sem compilador) é necessário para rodar o Spark. A camada de dependências fica em cache entre builds.
- **Limitações e riscos:** depende de o espelho Debian continuar servindo bookworm; a imagem tem ~1 GB por causa do JRE e do pyspark. Não consegui construir a imagem no meu ambiente de desenvolvimento (registro do Docker Hub inacessível); os estágios foram validados com Python 3.10.20 + os mesmos pacotes pinados, e o build deve ser conferido com `docker build`.
- **O que mudaria em outro cenário:** se o enunciado aceitasse JDK 21, usaria a base trixie; para imagem menor, multi-stage com `jlink` gerando um JRE só com os módulos que o Spark usa.

## wordcount
- **Problema:** contar as palavras de `titles.txt` (250 mil linhas na escala, só 200 títulos distintos e 18 palavras distintas) seguindo o paradigma do Hadoop, com ordenação `count` desc, `word` asc.
- **Escolha:** MapReduce implementado com as fases explícitas em funções separadas: *input split* (blocos de linhas sem quebrar registro), *map* (`(palavra, 1)`), *combine* (soma local), *partition* (CRC32 da chave % R), *shuffle & sort* (junta a partição r de todos os mappers e ordena por chave) e *reduce* (soma). Mappers e reducers rodam em processos separados (`ProcessPoolExecutor`), trocando só pares chave/valor.
- **Alternativas consideradas:** (a) Hadoop Streaming com `mapper.py`/`reducer.py`; (b) `rdd.flatMap().map().reduceByKey()` no Spark; (c) `collections.Counter`.
- **Por que a escolha:** o container não tem Hadoop nem rede, e subir HDFS/YARN para 215 bytes seria desproporcional; no Spark as fases ficariam escondidas dentro do `reduceByKey`, e o requisito pede as etapas explícitas. O *combiner* é decisivo para estes dados: com 18 palavras distintas, cada mapper envia no máximo 18 pares ao shuffle em vez de um par por token (750 mil tokens na escala). Usei CRC32 e não `hash()` porque o hash de `str` do Python muda por processo e cada mapper roda em outro processo. Teste: resultado paralelo = sequencial = `Counter` (`tests/test_wordcount.py`).
- **Limitações e riscos:** roda numa máquina só (paralelismo por processo, não por nó); o arquivo inteiro é lido para dividir em splits; sem tolerância a falha de tarefa.
- **O que mudaria em outro cenário:** com arquivos de vários GB distribuídos, usaria Hadoop Streaming ou Spark lendo do HDFS/S3, mantendo map, combine e reduce como estão.

## stream
- **Problema:** contar eventos por `event_type` consumindo `events.jsonl` como fluxo (60 eventos na amostra, 5 mi na escala), entregando o acumulado ao final.
- **Escolha:** Spark Structured Streaming. Um "produtor" publica os eventos, em ordem, como micro-lotes numerados (escrita atômica por `rename`) num diretório que faz papel de tópico; o consumidor usa `readStream` com schema explícito e `maxFilesPerTrigger=1` (um trigger por lote), agregação com estado (`groupBy(event_type).count()`), `outputMode("complete")`, sink de memória, checkpoint e `trigger(availableNow=True)` para encerrar quando o tópico acaba. Tamanho do lote: 20 eventos (3 triggers na amostra), crescendo para no máximo 50 lotes na escala.
- **Alternativas consideradas:** (a) Kafka + `readStream.format("kafka")`; (b) fonte `rate`/`socket` do Spark; (c) ler o arquivo como lote e contar.
- **Por que a escolha:** não há Kafka nem rede no container. A fonte de arquivos é a fonte de streaming nativa do Spark que não depende de serviço externo, e mantém o contrato de um tópico (append-only, ordenado, consumido por offset com checkpoint). Trocar para Kafka muda só o `readStream`. O estado da contagem é mantido pelo *state store* entre triggers, ou seja, é processamento incremental de fato. Com lotes fixos de 20, a escala geraria 250 mil arquivos e triggers; limitar a 50 lotes manteve o pipeline completo em 2 min 13 s.
- **Limitações e riscos:** o "produtor" é simulado; o sink de memória guarda o resultado no driver (adequado para 3 chaves, não para alta cardinalidade); `availableNow` encerra a query, enquanto um fluxo real ficaria ligado.
- **O que mudaria em outro cenário:** em produção, Kafka particionado por `user_id`, sink Delta/Parquet em vez de memória, *watermark* por `ts` para janelas de tempo.

## NoSQL
- **Problema:** modelar o catálogo (10 produtos na amostra, 250 mil na escala) e contar produtos por categoria como consulta do modelo; parser/printer com `parse(print(parse(x))) == parse(x)`.
- **Escolha:** **modelo de documentos** (estilo MongoDB): coleção `catalogo`, um documento autocontido por produto com `_id = product_id`, e a contagem como *aggregation pipeline* `[{$group: {_id: "$category", quantidade: {$sum: 1}}}, {$sort: {_id: 1}}]`, executada por um mini-motor de documentos (`Colecao` com `insert_many`, `find`, `aggregate`). O parser normaliza `product_id`→`int`, `price`→`float` e a ordem de campos; o printer serializa o array com a mesma ordem.
- **Alternativas consideradas:** (a) chave-valor (`product_id` → JSON) com índice secundário por categoria; (b) colunar (Cassandra) com tabela `produtos_por_categoria`; (c) MongoDB real com `pymongo`.
- **Por que a escolha:** o produto é sempre lido inteiro e os atributos variam por categoria num catálogo real (tamanho de roupa, voltagem de eletrônico): documento é o encaixe natural. Num modelo chave-valor a contagem por categoria exigiria varrer tudo no cliente; num colunar, uma tabela por consulta. Não há MongoDB no container (sem rede); o mini-motor implementa a semântica de `$group`/`$sort` e rejeita `_id` duplicado. O round-trip é provado com Hypothesis gerando catálogos aleatórios (inclusive `product_id` como `float` inteiro e unicode) em `tests/test_nosql.py`.
- **Limitações e riscos:** o motor é em memória, sem índices nem persistência; suporta só `$match`, `$group` (`$sum`) e `$sort`.
- **O que mudaria em outro cenário:** com o catálogo em produção, MongoDB/DocumentDB com índice em `category`; a pipeline de agregação seria a mesma.

## RDD
- **Problema:** receita por usuário (soma de `price` das compras), só usuários com compra, ordenado por `user_id` numérico; 6 usuários na amostra, 50 na escala.
- **Escolha:** só a API de RDD: `textFile` → `filter` (linhas vazias) → `map(json.loads)` → `filter(purchase)` → `map((user_id, price))` → `reduceByKey(add)` → `sortByKey` → `collect` (única ação).
- **Alternativas consideradas:** `aggregateByKey`/`combineByKey`; `groupByKey().mapValues(sum)`.
- **Por que a escolha:** `reduceByKey` combina no lado do map antes do shuffle; com 50 chaves e 500 mil compras na escala, cada partição envia no máximo 50 pares, enquanto `groupByKey` mandaria as 500 mil linhas pela rede. `user_id` vira `int` antes do `sortByKey`, para a ordem ser numérica e não lexicográfica. Somar `float` é seguro aqui: os preços têm 2 casas e o erro acumulado (máximo de 2,4e-8 por usuário na escala, medido contra `Decimal`) não muda o arredondamento final de 2 casas.
- **Limitações e riscos:** `json.loads` em Python é o gargalo (serialização JVM↔Python); linha malformada derruba o estágio.
- **O que mudaria em outro cenário:** com dados sujos, `mapPartitions` com `try/except` contando rejeitados; com volume muito maior, `Decimal` para soma exata.

## SQL
- **Problema:** receita por categoria juntando `events.parquet` (eventos) e `products.parquet` (catálogo) por `product_id`.
- **Escolha:** API estruturada: `spark.read.parquet` → `createOrReplaceTempView("events"/"products")` → consulta SQL com `JOIN ... WHERE event_type = 'purchase' GROUP BY p.category ORDER BY category`.
- **Alternativas consideradas:** a mesma lógica na DSL de DataFrame (`filter().join().groupBy()`); *broadcast join* explícito.
- **Por que a escolha:** o requisito pede SQL; o Catalyst gera o mesmo plano que a DSL. O Parquet é colunar: a consulta lê só `product_id`, `event_type`, `price` e `category`. O join é *inner*, então compra de produto inexistente no catálogo não entra (mesma regra de integridade da silver na nuvem). O Spark já escolhe *broadcast* para `products` (2,5 MB em Parquet na escala, abaixo do limite padrão de 10 MB).
- **Limitações e riscos:** se o catálogo passar do limite de broadcast, vira *sort-merge join* com shuffle dos 5 mi de eventos.
- **O que mudaria em outro cenário:** com catálogo grande, eventos particionados/bucketizados por `product_id`; com preço como `decimal` na origem, soma exata.

## ML
- **Problema:** treinar e avaliar a árvore de decisão exigida (features `price`, `price_ratio`, `user_bucket`; rótulo `converteu`) com divisão e seeds fixas.
- **Escolha:** scikit-learn exatamente como especificado, lendo `features.parquet` com pandas; acurácia arredondada em 4 casas.
- **Alternativas consideradas:** Spark MLlib (`DecisionTreeClassifier`); incluir `event_type_idx`.
- **Por que a escolha:** a configuração exigida é do scikit-learn; o MLlib dividiria e treinaria de outro jeito e não reproduziria o número. `features.parquet` tem 48 MB na escala e cabe em memória. `event_type_idx` ficou de fora por ser vazamento de alvo (`converteu = 1` ⇔ `event_type_idx = 2`, medido em 100% das linhas).
- **Limitações e riscos:** o modelo é **pior que a linha de base** em escala (0,8112 contra 0,9000 do "nunca converte"), porque as features não têm sinal e a árvore sem limite decora ruído (644 969 folhas). Detalhes em `docs/analise.md`.
- **O que mudaria em outro cenário:** grão por sessão, features comportamentais, métricas para desbalanceamento (AUC-PR), validação temporal, e MLlib se as features não coubessem em memória.

## NLP
- **Problema:** contar tokens e classificar sentimento por léxico das reviews (15 na amostra, 1,25 mi na escala).
- **Escolha:** Spark: `RegexTokenizer(pattern="\\s+", gaps=True, toLowercase=False)` (equivale a `str.split()`), e contagem de tokens positivos/negativos com funções de ordem superior do Spark SQL (`filter` + `array_contains` sobre arrays literais), sem UDF Python; `pos` se positivos > negativos, `neg` se o contrário, senão `neu`.
- **Alternativas consideradas:** Python puro com `str.split()` e `set`; UDF Python no Spark; `Tokenizer` padrão do Spark ML.
- **Por que a escolha:** a contagem fica na JVM (sem serializar 1,25 mi de textos para Python) e escala com o cluster. O `Tokenizer` padrão converte para minúsculas e separa só por espaço simples, o que mudaria a contagem; o `RegexTokenizer` com `\s+` e `toLowercase=False` reproduz `str.split()` sem alterar o texto. Cada ocorrência conta (o token repetido conta duas vezes).
- **Limitações e riscos:** léxico sem negação, intensificadores no lado positivo e correspondência exata (sem acento/raiz). A concordância de 100% com o `rating` vem do vocabulário fechado de 9 frases do gerador (ver `docs/analise.md`).
- **O que mudaria em outro cenário:** normalização (acentos, *stemming*), janela de negação, ou um classificador treinado com o `rating` como rótulo.

## DW
- **Problema:** top 5 categorias por receita, `rank` a partir de 1, empate por `category` asc, a partir de `revenue_by_category.csv`.
- **Escolha:** Spark SQL com função de janela: `ROW_NUMBER() OVER (ORDER BY revenue DESC, category ASC)`, filtro `rank <= 5`; o CSV é lido com schema explícito e `revenue` como `DECIMAL(20,2)`.
- **Alternativas consideradas:** `RANK()`/`DENSE_RANK()`; ordenar em pandas e numerar.
- **Por que a escolha:** a regra pede desempate por nome, ou seja, ranks sempre distintos: `ROW_NUMBER` com as duas chaves faz isso; `RANK` daria o mesmo número a empates. Ler como `DECIMAL` faz a comparação de empate ser exata (como texto ou `float`, `100.10` e `100.1` poderiam divergir). Consulta de top-N com janela é o padrão de camada de consumo de DW (ver `docs/modelo-dimensional.md`).
- **Limitações e riscos:** subir a JVM para no máximo 5 linhas custa ~7 s (medido); `mode=FAILFAST` faz o estágio falhar se o CSV de entrada vier malformado (preferi falhar a ranquear errado).
- **O que mudaria em outro cenário:** sobre um DW real, a mesma janela direto na fato (`fato_eventos ⋈ dim_produto`), sem passar pelo CSV.

## visualização
- **Problema:** gerar `dashboard_dataset.csv` com `pct_share` e escolher gráficos que respondam perguntas de negócio.
- **Escolha:** estágio `viz` em pandas (`pct_share = revenue / soma × 100`, `f"{x:.2f}"`); gráficos em matplotlib (`docs/gerar_graficos.py`): barras horizontais de receita por categoria e barras do funil.
- **Alternativas consideradas:** Spark para o `viz`; pizza para participação; ferramenta de BI (QuickSight) sobre o Athena.
- **Por que a escolha:** a entrada tem no máximo 5 linhas: pandas é suficiente e é o formato que bibliotecas de gráfico consomem. A soma é feita sobre os valores do arquivo de entrada, como o enunciado define. Pizza foi descartada porque as fatias medidas ficam entre 19,66% e 20,20% e o olho não distingue; barras a partir de zero mostram que não há categoria dominante. Os gráficos usam a escala (500 mil compras), não a amostra (6 compras).
- **Limitações e riscos:** gráficos estáticos (PNG); `matplotlib` não está em `requirements.txt`, então a geração das imagens roda fora do container da correção.
- **O que mudaria em outro cenário:** dashboard interativo lendo a API (`/top-categorias`) ou a gold no Athena.

## pipeline integrado
- **Problema:** rodar os estágios em sequência a partir do diretório bruto e gravar `pipeline_summary.json` com 7 chaves fixas.
- **Escolha:** orquestração em Python chamando o `executar` de cada estágio, gravando as saídas intermediárias e **relendo os arquivos** para montar o resumo; uma única SparkSession compartilhada; `sentiment_counts` sempre com `neg`, `neu`, `pos` (zero quando ausente).
- **Alternativas consideradas:** chamar `./run.sh` de cada estágio em subprocesso; orquestrador (Airflow/Make).
- **Por que a escolha:** reler os arquivos garante que o resumo é exatamente o que cada estágio grava (o mesmo que a correção verifica isoladamente). Compartilhar a SparkSession evita subir a JVM 7 vezes: o pipeline completo roda em ~17 s na amostra e 2 min 13 s na escala. Airflow seria infraestrutura demais para um container sem rede.
- **Limitações e riscos:** execução sequencial (estágios independentes, como `nlp` e `rdd`, poderiam rodar em paralelo); falha de um estágio interrompe o pipeline.
- **O que mudaria em outro cenário:** em produção, um DAG (Airflow/Step Functions) com retries por estágio e estágios independentes em paralelo.

## api
- **Problema:** serviço HTTP real, em processo próprio, concorrente, somente leitura, pronto em até 30 s, sem rede nem dependências novas.
- **Escolha:** `http.server.ThreadingHTTPServer` da biblioteca padrão; dados carregados e validados na inicialização em estruturas imutáveis; roteamento explícito; 404 para caminho inexistente, 405 (com `Allow: GET, HEAD`) para outros métodos; JSON com `sort_keys=True`; SIGTERM encerra limpo.
- **Alternativas consideradas:** FastAPI + Uvicorn; Flask; servidor assíncrono com `asyncio`.
- **Por que a escolha:** FastAPI/Flask não estão em `requirements.txt` e o ambiente deve ser igual ao pedido; o container não tem rede para instalar nada na correção. Com 4 arquivos pequenos em memória, cada requisição é uma leitura de dicionário: uma thread por conexão atende a concorrência sem lock. Sobe em menos de 1 s porque não usa Spark.
- **Limitações e riscos:** sem validação de schema automática nem OpenAPI; thread por conexão não escala para milhares de conexões simultâneas; dados só atualizam reiniciando o processo.
- **O que mudaria em outro cenário:** com tráfego real, FastAPI/Uvicorn atrás de um balanceador, leitura da gold no Athena ou num banco, e cache.

---

## Nuvem (AWS)

### Alternativa ao recurso bloqueado para criar o bucket
- **Problema:** `aws_s3_bucket` é bloqueado por SCP no Learner Lab, mas o bucket precisa ser privado, gerenciado pelo Terraform e removido no `destroy`.
- **Escolha:** `aws_cloudformation_stack` com um `AWS::S3::Bucket` (Block Public Access completo, `BucketOwnerEnforced`, SSE-S3, `DeletionPolicy: Delete`) e `terraform_data` com provisioner de destroy que esvazia o bucket antes de a stack ser apagada.
- **Alternativas consideradas:** provider `awscc` (Cloud Control); `aws s3 mb` em `local-exec`.
- **Por que a escolha:** mantém o bucket no `plan`/`apply`/`destroy` sem um segundo provider (o enunciado fixa `aws 5.31.0`); o CloudFormation cria o bucket por conta própria sem as dezenas de leituras de configuração que o provider faz. O `local-exec` tiraria o bucket do estado.
- **Limitações e riscos:** o esvaziamento depende da AWS CLI na máquina; alterações no bucket passam por update de stack.
- **O que mudaria em outro cenário:** numa conta sem a SCP, `aws_s3_bucket` + `aws_s3_bucket_public_access_block` com `force_destroy = true`.

### Definição e propósito de cada camada (`raw`, `silver`, `gold`)
- **Problema:** separar dado de origem, dado confiável e dado de negócio, com consumidores diferentes.
- **Escolha:** `raw/` = arquivos do gerador sem alteração, um prefixo por entidade (imutável, permite reprocessar e auditar); `silver/` = Parquet + Snappy, tipado (`decimal(12,2)` para dinheiro), validado e deduplicado, eventos particionados por `event_type`, com os rejeitados em `quarentena/`; `gold/` = agregados de negócio pequenos e sem dado pessoal, catalogados pelo crawler.
- **Alternativas consideradas:** duas camadas (raw → gold direto); silver em JSON.
- **Por que a escolha:** sem silver, cada agregado da gold repetiria a validação e o parse do JSON (a parte mais cara: 654 MB de JSON contra 102,5 MB da silver). A silver é o ponto de reuso para ciência de dados e novas golds.
- **Limitações e riscos:** três cópias do dado (raw + silver ocupam ~1,14× o raw com a compressão medida); o job reescreve silver inteira a cada execução.
- **O que mudaria em outro cenário:** com chegada diária, raw particionado por data de chegada e silver incremental (merge por `event_id`).

### Regras de validação da silver e tratamento dos rejeitados
- **Problema:** garantir tipos, campos obrigatórios, domínio, preço e unicidade, sem perder o registro rejeitado.
- **Escolha:** ler tudo como texto, aplicar regras ordenadas (primeiro motivo vence): `json_malformado`, `campo_obrigatorio_nulo`, `tipo_invalido`, `event_type_fora_do_dominio`, `preco_invalido`, `ts_fora_da_faixa`, `produto_inexistente`, `event_id_duplicado`; rejeitados vão para `quarentena/entidade=…/` com o registro original e o motivo. Detalhes em `aws-lab/REGRAS_SILVER.md`.
- **Alternativas consideradas:** `mode=DROPMALFORMED` do Spark; schema tipado direto na leitura; corrigir automaticamente (ex.: preço negativo → absoluto).
- **Por que a escolha:** `DROPMALFORMED` e cast direto descartam ou anulam valores em silêncio; lendo como texto, sei distinguir "ausente" de "inválido" e guardar `"abc"` na quarentena. Corrigir automaticamente esconderia o erro da origem. Teto de preço de 100 000 porque o máximo medido é 549,89: pega erro de unidade sem rejeitar produto caro legítimo. Teste com um registro sujo por regra: 10 de 10 na quarentena, 0 limpo rejeitado.
- **Limitações e riscos:** um registro com dois problemas só registra o primeiro; o teto de preço é arbitrário para um catálogo que mude de faixa.
- **O que mudaria em outro cenário:** registrar todos os motivos num array; limites de preço por categoria calculados da própria silver.

### Escolha das tabelas gold
- **Problema:** ao menos 2 tabelas de negócio, sendo uma a receita por categoria.
- **Escolha:** `receita_por_categoria` (mesma regra do estágio `sql`, + nº de compras), `funil_por_categoria` (views, carrinhos, compras e taxas), `vendas_mensais` (receita, compras, compradores e ticket médio por mês, 115 meses na escala) e `avaliacao_por_categoria` (nº de reviews e nota média).
- **Alternativas consideradas:** receita por usuário (estágio `rdd`) na gold.
- **Por que a escolha:** são as perguntas da visualização e do modelo dimensional (receita, funil, sazonalidade, satisfação). Receita por usuário ficou fora porque exporia dado pessoal na camada mais acessada (ver privacidade em `fundamentos.md`). Validação: `receita_por_categoria` em escala = saída do estágio `sql`, centavo a centavo.
- **Limitações e riscos:** agregados fixos; nova pergunta exige novo job ou consulta na silver.
- **O que mudaria em outro cenário:** com muitos consumidores, a fato e as dimensões do modelo dimensional na gold, em vez de agregados prontos.

### Tipo e número de workers do job
- **Problema:** dimensionar o Glue Job para 5 mi de eventos (840 MB de JSON) no Lab e para 1 TB por base no cenário de custo.
- **Escolha:** `G.1X × 2` no Lab; `G.1X × 20` no cenário de 1 TB (variáveis `glue_worker_type` e `glue_number_of_workers`).
- **Alternativas consideradas:** `G.2X`; mais workers no Lab.
- **Por que a escolha:** medido localmente, o job gasta ~193 núcleo·s nos 5 mi; com 1 executor de 4 núcleos são ~50 s, menos que a partida do Glue, então mais workers só aumentariam custo (mínimo de 1 min por DPU). 16 GB por worker sobram para o shuffle da deduplicação. Para 1 TB por base, a extrapolação linear dá ~211 núcleo·h: 20 workers terminam em ~2,8 h (conta em `aws-lab/nuvem.md`).
- **Limitações e riscos:** extrapolação linear a partir de uma máquina local; o tempo real do Glue precisa ser confirmado no Lab.
- **O que mudaria em outro cenário:** *auto scaling* do Glue 4.0 ou `G.2X` se o shuffle passar a derramar em disco.

### Organização física dos dados comparada no Athena
- **Problema:** mostrar o efeito da organização física no volume escaneado (custo) e no tempo das consultas.
- **Escolha:** a mesma tabela de eventos em `raw_events` (JSON Lines, sem partição) e `silver_events` (Parquet + Snappy, particionada por `event_type` com *partition projection*), consultadas com a mesma pergunta (receita das compras).
- **Alternativas consideradas:** particionar a silver por data; comparar Parquet com e sem partição.
- **Por que a escolha:** `event_type` tem 3 valores e a consulta mais frequente filtra `purchase` (10,0% dos eventos); partição diária criaria ~3 473 pastas com ~1 440 eventos cada (arquivos minúsculos, ruins para o Athena). Raw × silver mostra três efeitos de uma vez: poda de partição, leitura colunar e compressão (654 MB → 102,5 MB; partição `purchase` = 10,7 MB). Partition projection dispensa `MSCK REPAIR`.
- **Limitações e riscos:** consultas que não filtram `event_type` não ganham com a partição (só com o formato colunar).
- **O que mudaria em outro cenário:** com consultas dominadas por período, partição por mês (`ano_mes`, ~115 valores) em vez de `event_type`.
