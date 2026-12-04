#!/usr/bin/env bash
# Executa as consultas de aws-lab/scripts/athena/*.sql e imprime, para cada uma,
# o resultado, o volume escaneado e o tempo de execução (dados da seção 3 de
# aws-lab/nuvem.md).
#
# Uso: aws-lab/scripts/consultar_athena.sh <database> <workgroup>
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DB="${1:?informe o database do Glue}"
WG="${2:?informe o workgroup do Athena}"
export AWS_DEFAULT_REGION="us-east-1"

for sql in "${RAIZ}"/aws-lab/scripts/athena/*.sql; do
  echo "=== $(basename "${sql}")  [$(date -u +%Y-%m-%dT%H:%M:%SZ)]"
  ID="$(aws athena start-query-execution \
        --query-string "$(grep -v '^--' "${sql}")" \
        --query-execution-context "Database=${DB}" \
        --work-group "${WG}" --query QueryExecutionId --output text)"
  while true; do
    ESTADO="$(aws athena get-query-execution --query-execution-id "${ID}" --query QueryExecution.Status.State --output text)"
    [[ "${ESTADO}" == "QUEUED" || "${ESTADO}" == "RUNNING" ]] || break
    sleep 2
  done
  aws athena get-query-execution --query-execution-id "${ID}" \
    --query 'QueryExecution.{estado:Status.State,bytes_escaneados:Statistics.DataScannedInBytes,ms_execucao:Statistics.EngineExecutionTimeInMillis,erro:Status.StateChangeReason}'
  if [[ "${ESTADO}" == "SUCCEEDED" ]]; then
    aws athena get-query-results --query-execution-id "${ID}" --output text \
      --query 'ResultSet.Rows[].Data[].VarCharValue' | head -20
  fi
done
