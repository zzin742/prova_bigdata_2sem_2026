# Planejamento do projeto: plataforma de dados da MercadoFacil

> Escrito antes da implementação. A seção "Revisão ao fim do projeto", no final,
> registra o que mudou em relação ao planejado e por quê.

## Problema de negócio

A MercadoFacil gera eventos de navegação e compra (`view`, `add_to_cart`,
`purchase`), mantém um catálogo de produtos e recebe avaliações em texto livre.
Hoje esses dados estão em arquivos soltos, em formatos diferentes (JSON Lines,
JSON, Parquet, texto), sem validação e sem um lugar único de consulta. A empresa
não consegue responder com confiança perguntas simples como "quanto cada
categoria fatura?", "onde o funil perde clientes?" e "o que os clientes dizem
dos produtos?", e não tem uma base para modelos preditivos.

## Objetivos (mensuráveis)

| # | Objetivo | Meta | Como medir |
|---|---|---|---|
| O1 | Pipeline reprodutível de ponta a ponta | os 11 estágios com código de saída 0 no container, sem rede | `./run.sh` de cada estágio + suíte `pytest` |
| O2 | Resultados corretos | 100% dos valores iguais a um cálculo independente | oráculo em pandas comparando valor a valor |
| O3 | Processar o volume em escala localmente | pipeline completo sobre 5 mi de eventos em menos de 5 min num container de 2 núcleos | tempo de parede medido |
| O4 | Qualidade de dados na nuvem | 100% dos registros inválidos injetados na quarentena com o motivo certo; 0 registro válido rejeitado | métricas do job (`quarentena_por_motivo`) |
| O5 | Consulta barata | consulta de receita na silver escanear ≥ 10× menos bytes que no raw | volume escaneado mostrado pelo Athena |
| O6 | Serviço de consulta | API responder `/health` em < 30 s e atender requisições concorrentes | testes da API |
| O7 | Custo conhecido | estimativa mensal para 1 TB por base, com fonte de cada preço | `aws-lab/nuvem.md` |

## Dados e fontes

| Fonte | Formato | Volume (amostra / escala) | Uso |
|---|---|---|---|
| `events` | JSONL e Parquet | 60 / 5 000 000 linhas (654 MB JSONL) | fluxo, receita, funil, ML |
| `products` | array JSON e Parquet | 10 / 250 000 | catálogo, categoria, NoSQL |
| `reviews` | JSONL | 15 / 1 250 000 | NLP de sentimento |
| `titles.txt` | texto, 1 título por linha | 10 / 250 000 | contagem de palavras |
| `features.parquet` | Parquet | 60 / 5 000 000 | treino do modelo de conversão |

Origem única: `gerar_dados.py` (determinístico, seed 42). A amostra é a base da
correção automática; a escala é a base da nuvem e das análises.

## Ferramentas de Big Data (e por que cada uma)

| Necessidade | Ferramenta | Por quê |
|---|---|---|
| Ambiente igual ao da correção | Docker (`python:3.10-slim-bookworm` + OpenJDK 17) | o enunciado exige Python 3.10 + JDK 17; bookworm é a última base Debian com o pacote OpenJDK 17 |
| Contagem distribuída clássica | MapReduce próprio (map, combine, partition, shuffle, reduce em processos) | o requisito é o paradigma do Hadoop; um cluster Hadoop não cabe num container sem rede |
| Fluxo de eventos | Spark Structured Streaming | mesma API de DataFrame do resto, estado de agregação com checkpoint, troca de fonte para Kafka sem reescrever a lógica |
| Catálogo | modelo de documentos (coleção + pipeline de agregação estilo MongoDB) | produto é um registro autocontido, lido inteiro, com atributos que variam por categoria |
| Receita por usuário | Spark RDD | requisito do tema (API de baixo nível) |
| Receita por categoria, ranking | Spark SQL sobre Parquet | junção e agregação declarativas; Parquet colunar |
| Modelo de conversão | scikit-learn | configuração exigida; dados de features cabem em memória |
| Sentimento | Spark ML (`RegexTokenizer`) + funções de array do Spark SQL | roda na JVM, sem UDF Python, escala com as reviews |
| API | `http.server.ThreadingHTTPServer` | sem dependência nova, roda sem rede, concorrente por threads |
| Nuvem | S3 + Glue (Spark) + Glue Crawler + Athena, via Terraform | serviços liberados no Learner Lab; armazenamento separado da computação; infra como código recriável |

## Arquitetura

![Arquitetura](img/arquitetura.png)

Fonte editável: [`img/arquitetura.dot`](img/arquitetura.dot) (Graphviz:
`dot -Tpng -Gdpi=110 docs/img/arquitetura.dot -o docs/img/arquitetura.png`).

**Decisões de desenho**

1. **Duas zonas de execução com o mesmo código de transformação.** Tudo que a
   correção executa roda **local**, no container, sem rede (faixa azul). A
   **nuvem** (faixa laranja) processa o volume em escala. O job do Glue é o mesmo
   script que roda localmente sobre um volume pequeno: o que é testado sem AWS é
   o que roda na AWS.
2. **Camadas medalhão na nuvem.** `raw` guarda os arquivos exatamente como
   chegaram (permite reprocessar e auditar); `silver` é Parquet tipado e
   validado, com os rejeitados em `quarentena/`; `gold` guarda só agregados de
   negócio, pequenos e sem dado pessoal. Cada camada tem um consumidor diferente
   (engenharia, ciência de dados, negócio).
3. **Encadeamento por arquivo.** `sql → dw → viz` e `pipeline → api` se
   comunicam por arquivos com nome fixo, como pede a correção (cada estágio roda
   isolado). O `pipeline` reaproveita uma única SparkSession para não subir a JVM
   9 vezes.
4. **A API só lê.** Carrega os arquivos na inicialização e serve de memória;
   é a camada de serviço para dashboards.
5. **Catálogo e consulta.** O crawler cataloga a gold; raw e silver de eventos
   são declarados pelo Terraform para a comparação de organização física no
   Athena.

## Riscos

| Risco | Prob. | Impacto | Mitigação |
|---|---|---|---|
| Diferença de casas decimais/ordenação reprova estágio inteiro | média | alto | formatar com `f"{x:.2f}"`, oráculo independente, testes por estágio |
| Spark não subir no container sem rede | média | alto | driver em `127.0.0.1`, UI desligada, JDK 17 testado |
| Imagem `python:3.10-slim` mudar de base Debian e perder o OpenJDK 17 | alta | alto | fixar `-bookworm` |
| Sessão do Learner Lab expirar no meio do job (~4 h) | alta | médio | rodar primeiro com volume pequeno, `destroy` ao fim de cada sessão, nota base da Parte B independe da AWS |
| SCP bloquear recurso do Terraform | alta | médio | bucket por CloudFormation; LabRole por ARN; nenhum recurso IAM |
| Dados sintéticos sem sinal para ML | alta | baixo | comparar com linha de base e documentar (`analise.md`) |
| Credencial vazar no Git | baixa | alto | `.gitignore`, `terraform.tfvars` fora do versionamento, variáveis de ambiente |

## Cronograma

| Etapa | Entregas | Duração |
|---|---|---|
| 1. Planejamento | este documento, desenho de arquitetura, `Dockerfile` | 1 dia |
| 2. Estágios de lote | `wordcount`, `nosql`, `rdd`, `sql`, `ml`, `nlp`, testes | 2 dias |
| 3. Fluxo e encadeados | `stream`, `dw`, `viz`, `pipeline` | 1 dia |
| 4. API | `api`, testes, `docs/api.md` | 1 dia |
| 5. Nuvem sem AWS | Terraform (`fmt`/`validate`), job local, regras da silver | 2 dias |
| 6. Nuvem com AWS | `apply`, upload, job, crawler, Athena, evidências, `destroy` | 1 sessão do Lab (~4 h) |
| 7. Documentação e análise | fundamentos, modelo dimensional, visualização, análise, decisões, custo | 2 dias |
| 8. Revisão final | rodar tudo no container limpo, revisar desenho e este plano | 1 dia |

## Revisão ao fim do projeto

O que mudou em relação ao planejado, e por quê:

1. **Micro-lotes do `stream` e splits do `wordcount` passaram a ser
   adaptativos.** O plano era lotes fixos de 20 eventos e splits de 64 bytes. Na
   escala isso daria 250 mil micro-lotes e ~80 mil splits, e o overhead de
   agendamento dominaria o tempo. Agora o tamanho cresce com o volume (no máximo
   50 lotes e 16 splits); na amostra o comportamento é idêntico ao planejado.
2. **Gold com 4 tabelas em vez de 2.** Além de `receita_por_categoria` e
   `funil_por_categoria`, entraram `vendas_mensais` (série temporal para o
   dashboard) e `avaliacao_por_categoria` (liga reviews ao catálogo), porque o
   custo marginal era zero e respondem perguntas que o modelo dimensional
   levantou.
3. **Partição da silver por `event_type`, não por data.** O plano previa
   particionar por data. Medindo, a origem tem 3 473 dias para 5 mi de eventos
   (~1 440 eventos por dia): partição diária criaria milhares de arquivos
   minúsculos. `event_type` tem 3 valores e casa com o filtro mais comum
   (compras = 10% dos dados).
4. **A expectativa sobre o modelo foi revista.** O objetivo implícito era "um
   modelo de conversão". A análise mostrou que, com as features permitidas, a
   árvore fica **abaixo** da linha de base em escala (0,81 × 0,90); o entregável
   passou a incluir essa avaliação crítica e o que seria preciso para um modelo
   útil.
5. **Desenho de arquitetura.** Ganhou a seta "mesmo script" entre o job local e
   o Glue Job (decisão 1) e a comparação raw × silver no Athena, que não estavam
   no rascunho inicial.
