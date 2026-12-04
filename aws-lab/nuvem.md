# Nuvem: ingestão e pré-processamento na AWS

Ambiente: **AWS Academy Learner Lab**, região `us-east-1`, credenciais
temporárias da sessão `voclabs` e permissões da **LabRole**. Toda a infra está em
`aws-lab/infra/` (Terraform, provider `hashicorp/aws` fixado em `5.31.0`).

> Campos marcados com **[preencher]** dependem da execução no Lab (números do
> console). O resto foi medido localmente com o mesmo script do job.

## Restrições do Learner Lab e como foram contornadas

| Restrição | Contorno |
|---|---|
| O recurso nativo `aws_s3_bucket` é bloqueado por SCP | o bucket é um `AWS::S3::Bucket` dentro de uma `aws_cloudformation_stack` gerenciada pelo Terraform (detalhes abaixo) |
| Não é permitido criar roles nem policies IAM | Glue Job e crawler usam a **LabRole** por ARN (`var.lab_role_arn`); nenhum `aws_iam_*` no código |
| Credenciais expiram a cada sessão (~4 h) | nada de credencial no repositório; o provider lê as variáveis de ambiente da sessão; `terraform destroy` no fim de cada sessão |
| Só `us-east-1` | `var.aws_region` tem `validation` que recusa outra região |
| O CloudFormation não apaga bucket com objetos | `terraform_data.esvaziar_bucket` roda `aws s3 rm --recursive` no `destroy`, **antes** da stack (depende dela pelo `input`) |

### Alternativa ao `aws_s3_bucket`

O provider, ao criar e ler um `aws_s3_bucket`, chama dezenas de APIs de leitura
de configuração (`GetBucketAccelerateConfiguration`, `GetBucketObjectLockConfiguration`,
`GetBucketRequestPayment`…), e a SCP do Lab nega parte delas. O CloudFormation
cria o bucket com uma única chamada de criação feita pelo próprio serviço, e o
Terraform só gerencia a stack.

- **Escolha:** `aws_cloudformation_stack` com o template inline (`jsonencode`),
  bucket privado (Block Public Access nas 4 opções, `BucketOwnerEnforced`,
  criptografia SSE-S3) e `DeletionPolicy: Delete`. Nome e ARN saem como `Outputs`
  da stack e alimentam o resto da infra.
- **Alternativas consideradas:** (a) provider `awscc` (Cloud Control API), que
  também evita o `aws_s3_bucket`, mas acrescenta um segundo provider e o enunciado
  fixa só o `aws`; (b) criar o bucket com `aws s3 mb` num `local-exec`, que tira o
  bucket do estado do Terraform (o `plan` não enxerga deriva).
- **Por que:** continua declarativo (o `plan` mostra a stack), o `destroy` remove
  tudo e não depende de outro provider.
- **Limitações:** mudanças de propriedade do bucket passam por *update* da stack
  (mais lento); o esvaziamento no `destroy` depende da AWS CLI na máquina de quem
  roda o Terraform.

## 1. Reprodução

Pré-requisitos: Terraform ≥ 1.5, AWS CLI v2, Python 3.10 com `requirements.txt`.
Credenciais copiadas de **AWS Details → Show** para `~/.aws/credentials` (ou
variáveis `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`).

```bash
# 0. (da raiz do repositório) validação sem AWS
terraform -chdir=aws-lab/infra init
terraform -chdir=aws-lab/infra fmt -check
terraform -chdir=aws-lab/infra validate

# 1. job local sobre volume pequeno (sem AWS): gera dados, injeta sujeira, roda o job
aws-lab/scripts/rodar_job_local.sh 20000

# 2. dataset em escala: primeiro pequeno, depois o completo (5 milhões de eventos)
python gerar_dados.py --modo escala --seed 42 --volume 200000 --saida aws-lab/data/escala
# python gerar_dados.py --modo escala --seed 42 --saida aws-lab/data/escala

# 3. variáveis do aluno (arquivo NÃO versionado)
cp aws-lab/infra/terraform.tfvars.example aws-lab/infra/terraform.tfvars
aws iam get-role --role-name LabRole --query Role.Arn --output text   # cole em lab_role_arn
# edite bucket_name (ex.: mercadofacil-<ra>-<sufixo>)

# 4. infra
aws sts get-caller-identity                       # evidência 1
terraform -chdir=aws-lab/infra plan
terraform -chdir=aws-lab/infra apply              # evidência 2

# 5. upload para raw/, Glue Job, crawler e Athena  (evidências 3, 4 e 5)
aws-lab/scripts/executar_aws.sh aws-lab/data/escala

# 6. fim da sessão
terraform -chdir=aws-lab/infra destroy            # evidência 6
```

`executar_aws.sh` lê os nomes dos recursos dos `output`s do Terraform, envia os
arquivos para `s3://<bucket>/raw/<entidade>/`, dispara o job, espera
`SUCCEEDED`, roda o crawler e executa as consultas de `aws-lab/scripts/athena/`.

## 2. Custo e dimensionamento

### Tipo e número de workers do Glue Job

- **Problema:** processar `raw → silver → gold` com uma janela de deduplicação
  por `event_id` e joins com produtos. No Lab o maior volume é o padrão do gerador:
  5 milhões de eventos, 654 MB de JSONL de eventos, 801 MiB (840 MB) somando
  produtos e reviews.
- **Medição local:** o mesmo script, em 2 núcleos, processou os 5 milhões de
  eventos + 250 mil produtos + 1,25 milhão de reviews em **96,7 s** (≈ 193
  núcleo·s, ou 0,24 núcleo·s por MiB de JSON).
- **Escolha para o Lab:** `G.1X` (4 vCPU, 16 GB, 1 DPU) × **2 workers** — o
  mínimo do Glue. Com 1 driver + 1 executor de 4 núcleos, a extrapolação dá
  ~50 s de processamento, menor que a partida do Glue (~1 min). Mais workers
  não reduziriam o tempo de parede de forma perceptível e aumentariam o custo,
  porque o Glue cobra por DPU com mínimo de 1 minuto.
- **Alternativas consideradas:** `G.2X` (8 vCPU, 32 GB, 2 DPU): só vale se o
  shuffle da deduplicação estourar a memória; com 16 GB por worker e 654 MB de
  entrada, não estoura. `G.025X` é só para jobs de streaming.
- **Tempo real no Lab:** 166 s de `ExecutionTime` e 332 `DPUSeconds`
  (2 × G.1X; saem impressos por `executar_aws.sh`).
- **O que mudaria:** no cenário de 1 TB por base (abaixo), `G.1X × 20` e
  `timeout` maior que os 30 min configurados.

### Custo de ponta a ponta para 1 TB por base

Preços públicos de `us-east-1`, consultados em **03/12/2026**:

| Item | Preço unitário | Fonte |
|---|---|---|
| Glue ETL (Spark) | US$ 0,44 por DPU-hora, cobrança por segundo, mínimo de 1 min | https://aws.amazon.com/glue/pricing/ |
| Glue crawler | US$ 0,44 por DPU-hora | https://aws.amazon.com/glue/pricing/ |
| Glue Data Catalog | 1 milhão de objetos e 1 milhão de requisições/mês grátis; depois US$ 1,00 por 100 mil objetos e US$ 1,00 por milhão de requisições | https://aws.amazon.com/glue/pricing/ |
| Athena | US$ 5,00 por TB escaneado, mínimo de 10 MB por consulta | https://aws.amazon.com/athena/pricing/ |
| S3 Standard | US$ 0,023 por GB-mês (primeiros 50 TB) | https://aws.amazon.com/s3/pricing/ (tabela de US East (N. Virginia)) |
| S3 requisições | PUT/COPY/POST/LIST US$ 0,005 por mil; GET US$ 0,0004 por mil | https://aws.amazon.com/s3/pricing/ |
| Entrada de dados da internet | grátis | https://aws.amazon.com/s3/pricing/ |

**Premissas**

1. Quatro bases de 1 TB cada no raw (eventos, produtos, reviews, features); o job
   processa as três em JSON (3 TB); `features` (já em Parquet) só é armazenada.
2. **Execução diária** reprocessando tudo (o desenho atual reescreve silver e
   gold a partir do raw).
3. Tempo de processamento extrapolado **linearmente** da medição local:
   0,24 núcleo·s/MiB × 3 145 728 MiB (3 TiB) ≈ 760 000 núcleo·s ≈ 211 núcleo·h.
   Com `G.1X × 20` (19 executores × 4 vCPU = 76 núcleos): 760 000 / 76 ≈ 2,8 h
   de parede → 20 DPU × 2,78 h ≈ **55,5 DPU-h por execução** (inclui o driver
   ocioso). Margem de erro alta: assume vCPU do Glue ≈ núcleo local e
   escala linear do shuffle.
4. Taxas de compressão medidas no job local (JSON → Parquet + Snappy da silver):
   eventos 654 MB → 102,5 MB (6,4×), produtos 35,3 MB → 2,6 MB (13,8×),
   reviews 150,4 MB → 13,7 MB (11,0×). Silver para 1 TB/base ≈ 160,5 + 74,1 +
   93,3 = **328 GB**. Gold: KB (5 linhas por categoria, 115 meses).
5. Retenção: raw e silver mantidos um mês inteiro em S3 Standard (sem versão
   antiga, pois o job sobrescreve).
6. Crawler: 1 execução por dia, ~0,5 DPU-h por execução (a gold tem 4 tabelas
   pequenas).
7. Athena: 1 000 consultas/dia em dashboards sobre a gold (cada uma cobrada pelo
   mínimo de 10 MB) + 100 consultas ad hoc/mês na silver de eventos lendo a
   partição `purchase` e uma coluna (≈ 3,4 GB por consulta).
8. Upload inicial de 4 TB com a AWS CLI em multipart de 8 MB: ≈ 524 mil PUTs.

**Conta (mensal, 30 dias)**

| Componente | Conta | US$/mês |
|---|---|---:|
| S3 raw | 4 096 GB × 0,023 | 94,21 |
| S3 silver | 328 GB × 0,023 | 7,54 |
| S3 requisições do job | ~25 mil GET (splits de 128 MB) + ~10 mil PUT por execução × 30 | ≈ 1,80 |
| **Glue Job** | 55,5 DPU-h × 0,44 × 30 | **732,60** |
| Glue crawler | 0,5 DPU-h × 0,44 × 30 | 6,60 |
| Data Catalog | < 1 mi de objetos e de requisições | 0,00 |
| Athena — gold | 1 000 × 30 × 10 MB = 300 GB ≈ 0,29 TB × 5 | 1,46 |
| Athena — silver ad hoc | 100 × 3,4 GB = 340 GB ≈ 0,33 TB × 5 | 1,66 |
| **Total recorrente** | | **≈ 845,87** |
| Upload inicial (uma vez) | 524 288 PUT × 0,005 / 1 000 | 2,62 |

**O que domina e o que eu mudaria**

- **Glue Job ≈ 87% do custo.** Reprocessar 3 TB todo dia é o desperdício
  principal. Mudanças, em ordem de impacto:
  1. **Processamento incremental**: o raw recebe só o lote do dia, particionado
     por data de chegada, e o job processa só a partição nova (Glue *job
     bookmarks* ou filtro por data). Se 1/30 dos dados chega por dia, o Glue cai
     para ~US$ 24/mês.
  2. **Origem em Parquet** em vez de JSON: a leitura do JSON é a parte mais cara
     do job (parse de texto de 654 MB contra 89 MB do mesmo dado em Parquet).
  3. Classe de execução *Flex* do Glue para jobs não urgentes (preço por DPU
     menor; conferir na página de preços antes de adotar).
- **S3 raw ≈ 11%.** Regra de *lifecycle* movendo o raw para uma classe infrequente
  depois de 30 dias, pois só é relido em reprocessamento.
- **Athena** é barato **porque** consulta Parquet particionado. A mesma consulta
  ad hoc sobre o raw JSON leria 1 TB por vez: 100 consultas = 100 TB = US$ 500/mês
  (ver seção 3).

## 3. Organização física dos dados (Athena)

Mesma tabela (eventos) em duas organizações, ambas catalogadas pelo Terraform
(`aws-lab/infra/glue.tf`):

| | `raw_events` | `silver_events` |
|---|---|---|
| Formato | JSON Lines, texto | Parquet + Snappy (colunar) |
| Partição | nenhuma | `event_type` (partition projection, domínio `view,add_to_cart,purchase`) |
| Tamanho (5 mi de eventos, medido localmente) | 654 MB | 102,5 MB no total; `purchase` = 10,7 MB |

Consulta idêntica nas duas (`aws-lab/scripts/athena/03_*.sql` e `04_*.sql`):

```sql
SELECT COUNT(*) AS compras, SUM(price) AS receita FROM <tabela> WHERE event_type = 'purchase'
```

| Tabela | Volume escaneado | Tempo de execução | Resultado |
|---|---:|---:|---|
| `raw_events` | 653.966.625 bytes (esperado ≈ 654 MB: o arquivo inteiro) | 1561 ms | 500338 compras; receita 1.2757928765000002E8 |
| `silver_events` | 2.122.071 bytes (esperado < 10,7 MB: só a partição `purchase` e só a coluna `price`) | 511 ms | 500338 compras; receita 127579287.65 |

A receita é a mesma nas duas. No raw, o `price` é lido como `double`, daí a notação
`E8` e o `…0002` de arredondamento; na silver, ele é gravado como decimal.

**Por que a diferença ocorre**

1. **Poda de partição:** o filtro `event_type = 'purchase'` é na coluna de
   partição; com partition projection o Athena monta o caminho
   `silver/events/event_type=purchase/` e nem lista as outras duas pastas
   (90% dos eventos são `view` ou `add_to_cart`, medido: 60,0% e 30,0%).
2. **Leitura colunar:** o Parquet guarda cada coluna separada; a consulta só
   precisa de `price` (e a contagem usa os metadados do *row group*). No JSON,
   cada linha inteira (event_id, user_id, product_id, ts…) é lida e parseada.
3. **Compressão e tipos binários:** o Parquet ocupa 6,4× menos que o JSON e
   guarda números em binário, sem parse de texto.

Como o Athena cobra por byte escaneado, a diferença de volume é a diferença de
custo: em 1 TB, a mesma consulta custaria ≈ US$ 5,00 no raw e ≈ US$ 0,02 na
silver.

## 4. IAM de menor privilégio (descrição, nada foi criado no Lab)

A LabRole é ampla. Em produção, a role do job teria **só** o necessário
(`<bucket>` e `<conta>` como parâmetros):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "ListarSoPrefixosDoLake", "Effect": "Allow", "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::<bucket>",
      "Condition": { "StringLike": { "s3:prefix": ["raw/*", "silver/*", "gold/*", "quarentena/*", "scripts/*", "glue-temp/*"] } } },
    { "Sid": "LerRawEScript", "Effect": "Allow", "Action": "s3:GetObject",
      "Resource": ["arn:aws:s3:::<bucket>/raw/*", "arn:aws:s3:::<bucket>/scripts/*"] },
    { "Sid": "EscreverCamadasDerivadas", "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": ["arn:aws:s3:::<bucket>/silver/*", "arn:aws:s3:::<bucket>/gold/*",
                   "arn:aws:s3:::<bucket>/quarentena/*", "arn:aws:s3:::<bucket>/glue-temp/*"] },
    { "Sid": "LogsDoGlue", "Effect": "Allow",
      "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
      "Resource": "arn:aws:logs:us-east-1:<conta>:log-group:/aws-glue/*" },
    { "Sid": "MetricasDoJob", "Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
      "Condition": { "StringEquals": { "cloudwatch:namespace": "Glue" } } }
  ]
}
```

- **Sem `s3:PutObject` em `raw/`**: o job não pode alterar a origem (o raw é
  imutável; quem escreve nele é a role de ingestão, separada).
- `DeleteObject` só nas camadas derivadas, porque o `overwrite` do Spark apaga a
  saída anterior.
- O crawler teria outra role: `s3:GetObject`/`ListBucket` só em `gold/*` e
  `glue:GetDatabase`, `glue:CreateTable`, `glue:UpdateTable`, `glue:GetTable*`
  restritos a `arn:aws:glue:us-east-1:<conta>:database/mercadofacil` e às suas
  tabelas.
- Quem consulta pelo Athena: `athena:StartQueryExecution`/`GetQuery*` no
  workgroup, leitura em `gold/*` e escrita só em `athena-results/*`.
- Trust policy da role do job: só `glue.amazonaws.com` pode assumi-la.

## Bônus

Não utilizado.