"""Estágio ``dw``: ranking das categorias (camada de consumo do Data Warehouse).

A entrada (``revenue_by_category.csv``) é tratada como uma tabela agregada
(*fato agregado* por categoria). O ranking usa uma função de janela analítica
em SQL — ``ROW_NUMBER() OVER (ORDER BY revenue DESC, category ASC)`` — que é
como consultas de top-N são escritas sobre um DW. ``revenue`` é lida como
``DECIMAL(20,2)`` para que empates sejam comparados de forma exata.
"""
from __future__ import annotations

from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql.types import DecimalType, StringType, StructField, StructType

from mercadofacil.io_utils import exigir_arquivo, fmt2, write_csv
from mercadofacil.spark_session import obter_spark

TOP_N = 5

SCHEMA_RECEITA = StructType(
    [
        StructField("category", StringType(), False),
        StructField("revenue", DecimalType(20, 2), False),
    ]
)

CONSULTA_TOP_CATEGORIAS = f"""
SELECT category, revenue, rank
FROM (
    SELECT category,
           revenue,
           ROW_NUMBER() OVER (ORDER BY revenue DESC, category ASC) AS rank
    FROM   receita_por_categoria
) ranqueado
WHERE  rank <= {TOP_N}
ORDER  BY rank ASC
"""


def top_categorias(spark: SparkSession, arquivo: Path) -> list[tuple[str, float, int]]:
    """Devolve ``(category, revenue, rank)`` das top-N categorias."""
    (
        spark.read.option("header", "true")
        .option("mode", "FAILFAST")
        .schema(SCHEMA_RECEITA)
        .csv(str(arquivo))
        .createOrReplaceTempView("receita_por_categoria")
    )
    linhas = spark.sql(CONSULTA_TOP_CATEGORIAS).collect()
    return [(r["category"], float(r["revenue"]), int(r["rank"])) for r in linhas]


def executar(
    entrada: Path, saida: Path, spark: SparkSession | None = None
) -> list[tuple[str, float, int]]:
    """Lê ``revenue_by_category.csv`` e grava ``top_categories.csv``."""
    arquivo = exigir_arquivo(entrada, "revenue_by_category.csv")
    spark = spark or obter_spark("mf-dw")
    resultado = top_categorias(spark, arquivo)
    write_csv(saida, ["category", "revenue", "rank"], ((c, fmt2(r), k) for c, r, k in resultado))
    return resultado
