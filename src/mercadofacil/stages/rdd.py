"""Estágio ``rdd``: receita por usuário com a API de RDD do Spark.

Só a API de baixo nível (``SparkContext``/``RDD``): transformações
(``map``, ``filter``, ``reduceByKey``, ``sortByKey``) e uma ação
(``collect``). Nenhum DataFrame é usado neste estágio.
"""
from __future__ import annotations

import json
from operator import add
from pathlib import Path

from pyspark.sql import SparkSession

from mercadofacil.io_utils import exigir_arquivo, fmt2, write_csv
from mercadofacil.spark_session import obter_spark


def receita_por_usuario(spark: SparkSession, arquivo: Path) -> list[tuple[int, float]]:
    """Calcula ``(user_id, soma de price das compras)`` ordenado por ``user_id``."""
    sc = spark.sparkContext
    linhas = sc.textFile(str(arquivo))                                   # RDD[str]
    eventos = linhas.filter(lambda l: l.strip() != "").map(json.loads)  # transformação
    compras = eventos.filter(lambda e: e.get("event_type") == "purchase")
    pares = compras.map(lambda e: (int(e["user_id"]), float(e["price"])))
    receita = pares.reduceByKey(add)                                     # shuffle por chave
    ordenado = receita.sortByKey(ascending=True)                         # ordem numérica
    return ordenado.collect()                                            # ação


def executar(entrada: Path, saida: Path, spark: SparkSession | None = None) -> list[tuple[int, float]]:
    """Lê ``events.jsonl`` e grava ``revenue_by_user.csv`` (``user_id,revenue``)."""
    arquivo = exigir_arquivo(entrada, "events.jsonl")
    spark = spark or obter_spark("mf-rdd")
    resultado = receita_por_usuario(spark, arquivo)
    write_csv(saida, ["user_id", "revenue"], ((u, fmt2(r)) for u, r in resultado))
    return resultado
