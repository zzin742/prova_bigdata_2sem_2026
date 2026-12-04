#!/usr/bin/env bash
# Fluxo completo na AWS (Learner Lab, us-east-1), depois do `terraform apply`.
#
# Uso (da raiz do repositório, com as credenciais do Learner Lab exportadas):
#   aws-lab/scripts/executar_aws.sh [diretorio_dataset]
#
# Etapas (cada uma gera uma evidência em aws-lab/evidencias/):
#   1. confere a identidade (sessão da LabRole/voclabs) e a região;
#   2. envia o dataset em escala para raw/ (um prefixo por entidade);
#   3. dispara o Glue Job e espera SUCCEEDED;
#   4. roda o crawler da gold e espera terminar;
#   5. executa as consultas do Athena (gold e comparação raw x silver).
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DADOS="${1:-${RAIZ}/aws-lab/data/escala}"
export AWS_DEFAULT_REGION="us-east-1"

tf_out() { terraform -chdir="${RAIZ}/aws-lab/infra" output -raw "$1"; }
agora() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }

BUCKET="$(tf_out bucket_name)"
JOB="$(tf_out glue_job_name)"
CRAWLER="$(tf_out glue_crawler_name)"
DB="$(tf_out glue_database_name)"
WG="$(tf_out athena_workgroup)"

echo "[$(agora)] 1. identidade"
aws sts get-caller-identity

echo "[$(agora)] 2. upload do dataset em escala para s3://${BUCKET}/raw/ (sem alteração)"
declare -A PREFIXO=(
  [events.jsonl]=events [products.json]=products [reviews.jsonl]=reviews
  [events.parquet]=events_parquet [products.parquet]=products_parquet
  [features.parquet]=features [titles.txt]=titles
)
for arquivo in "${!PREFIXO[@]}"; do
  if [[ -f "${DADOS}/${arquivo}" ]]; then
    aws s3 cp "${DADOS}/${arquivo}" "s3://${BUCKET}/raw/${PREFIXO[$arquivo]}/${arquivo}" --only-show-errors
  fi
done
aws s3 ls "s3://${BUCKET}/raw/" --recursive --human-readable --summarize

echo "[$(agora)] 3. Glue Job ${JOB}"
RUN_ID="$(aws glue start-job-run --job-name "${JOB}" --query JobRunId --output text)"
while true; do
  ESTADO="$(aws glue get-job-run --job-name "${JOB}" --run-id "${RUN_ID}" --query JobRun.JobRunState --output text)"
  echo "[$(agora)]    ${RUN_ID}: ${ESTADO}"
  case "${ESTADO}" in
    SUCCEEDED) break ;;
    FAILED|ERROR|TIMEOUT|STOPPED)
      aws glue get-job-run --job-name "${JOB}" --run-id "${RUN_ID}" --query JobRun.ErrorMessage --output text
      exit 1 ;;
  esac
  sleep 30
done
aws glue get-job-run --job-name "${JOB}" --run-id "${RUN_ID}" \
  --query 'JobRun.{estado:JobRunState,inicio:StartedOn,fim:CompletedOn,segundos:ExecutionTime,dpu_seg:DPUSeconds,workers:NumberOfWorkers,tipo:WorkerType}'

echo "[$(agora)] 4. crawler ${CRAWLER}"
aws glue start-crawler --name "${CRAWLER}"
sleep 20
while [[ "$(aws glue get-crawler --name "${CRAWLER}" --query Crawler.State --output text)" != "READY" ]]; do
  echo "[$(agora)]    crawler rodando..."
  sleep 20
done
aws glue get-tables --database-name "${DB}" --query 'TableList[].Name'

echo "[$(agora)] 5. Athena"
"${RAIZ}/aws-lab/scripts/consultar_athena.sh" "${DB}" "${WG}"
