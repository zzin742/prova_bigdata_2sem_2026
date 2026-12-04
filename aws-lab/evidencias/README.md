# Evidências da execução no Learner Lab

Um print por item, com número da conta, chaves e tokens **mascarados** e com
**data e hora visíveis** (os scripts imprimem `date -u` antes de cada etapa).
Nomes sugeridos:

| Arquivo | O que mostrar | Comando |
|---|---|---|
| `01_sts_identity.png` | identidade da sessão `voclabs`/LabRole e `us-east-1` no console | `aws sts get-caller-identity` |
| `02_terraform_apply.png` | `Apply complete!` com os outputs | `terraform -chdir=aws-lab/infra apply` |
| `03_s3_raw_escala.png` | volume total do raw (`Total Size`) | `aws s3 ls s3://<bucket>/raw/ --recursive --human-readable --summarize` |
| `04_glue_succeeded.png` | execução do job em `SUCCEEDED` (console do Glue ou CLI) | `aws-lab/scripts/executar_aws.sh` |
| `05_athena_gold.png` | consulta à `gold_receita_por_categoria` com o resultado | console do Athena ou `consultar_athena.sh` |
| `06_terraform_destroy.png` | `Destroy complete!` | `terraform -chdir=aws-lab/infra destroy` |

Opcional (reforça a seção 3 de `nuvem.md`): `07_athena_raw_vs_silver.png` com o
volume escaneado das consultas 03 e 04.
