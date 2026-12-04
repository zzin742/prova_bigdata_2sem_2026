#!/usr/bin/env bash
# Interface de Execução da prova:
#   ./run.sh <estagio> --input <entrada> --output <saida>
#   ./run.sh api --input <diretorio> [--port <porta>]
# Funciona a partir de qualquer diretório: resolve a raiz pelo caminho do script.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

export PYTHONPATH="${RAIZ}/src${PYTHONPATH:+:${PYTHONPATH}}"
export PYTHONHASHSEED=0
# Spark em modo local, sem rede: amarra o driver na interface de loopback.
export SPARK_LOCAL_IP="${SPARK_LOCAL_IP:-127.0.0.1}"
PY="${PYTHON:-$(command -v python3 || command -v python)}"
export PYSPARK_PYTHON="${PYSPARK_PYTHON:-${PY}}"
export PYSPARK_DRIVER_PYTHON="${PYSPARK_DRIVER_PYTHON:-${PY}}"

exec "${PY}" -m mercadofacil.cli "$@"
