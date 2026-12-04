"""Criação da SparkSession local, sem rede e sem UI.

Uma única sessão por processo: o estágio ``pipeline`` reaproveita a mesma
sessão para todos os estágios internos, evitando subir a JVM várias vezes.
"""
from __future__ import annotations

import logging
import os
import sys

from pyspark.sql import SparkSession

_LOG = logging.getLogger(__name__)


def obter_spark(nome_app: str = "mercadofacil") -> SparkSession:
    """Retorna (ou cria) a SparkSession local configurada para o container."""
    # O container roda sem rede: forçamos o loopback para o driver.
    os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)

    spark = (
        SparkSession.builder.appName(nome_app)
        .master(os.environ.get("SPARK_MASTER", "local[*]"))
        .config("spark.ui.enabled", "false")
        .config("spark.ui.showConsoleProgress", "false")
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.driver.bindAddress", "127.0.0.1")
        # Dados da amostra são pequenos: poucas partições de shuffle evitam
        # centenas de tarefas vazias. Em escala, o AQE reajusta.
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "4"))
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.streaming.schemaInference", "false")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    return spark
