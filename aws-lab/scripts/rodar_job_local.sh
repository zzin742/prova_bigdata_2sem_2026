#!/usr/bin/env bash
# Executa o job ETL localmente (sem AWS) sobre um volume pequeno.
#
# Uso (da raiz do repositório ou no container):
#   aws-lab/scripts/rodar_job_local.sh [volume] [diretorio_base]
#
# 1. gera o dataset em escala com volume reduzido (padrão 20 000 eventos);
# 2. cria uma cópia "suja" para exercitar a quarentena;
# 3. roda o job (raw -> silver/quarentena/gold) em disco;
# 4. mostra as gold e a quarentena.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${PYTHON:-python3}"
VOLUME="${1:-20000}"
BASE="${2:-${RAIZ}/aws-lab/data/local}"

"${PY}" "${RAIZ}/gerar_dados.py" --modo escala --seed 42 --volume "${VOLUME}" \
    --saida "${BASE}/raw_limpo" --formatos events.jsonl products.json reviews.jsonl
"${PY}" "${RAIZ}/aws-lab/scripts/injetar_sujeira.py" --origem "${BASE}/raw_limpo" --destino "${BASE}/raw"

time "${PY}" "${RAIZ}/aws-lab/job/etl_mercadofacil.py" \
    --raw-path "${BASE}/raw" \
    --silver-path "${BASE}/silver" \
    --gold-path "${BASE}/gold" \
    --quarentena-path "${BASE}/quarentena" | tee "${BASE}/metricas.json"

"${PY}" "${RAIZ}/aws-lab/scripts/mostrar_resultado_local.py" "${BASE}"
