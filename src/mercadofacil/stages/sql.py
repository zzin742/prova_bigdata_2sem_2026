"""Estágio ``sql``: receita por categoria com Spark SQL sobre Parquet."""
from __future__ import annotations

from pathlib import Path

from pyspark.sql import SparkSession

from mercadofacil.io_utils import exigir_diretorio, fmt2, write_csv
from mercadofacil.spark_session import obter_spark

CONSULTA_RECEITA_POR_CATEGORIA = """
SELECT p.category            AS category,
       SUM(e.price)          AS revenue
FROM   events   e
JOIN   products p
  ON   e.product_id = p.product_id
WHERE  e.event_type = 'purchase'
GROUP  BY p.category
ORDER  BY p.category ASC
"""


def receita_por_categoria(spark: SparkSession, diretorio: Path) -> list[tuple[str, float]]:
    """Registra as views ``events``/``products`` e executa a agregação em SQL."""
    for nome in ("events", "products"):
        caminho = diretorio / f"{nome}.parquet"
        if not caminho.exists():
            raise FileNotFoundError(f"arquivo de entrada não encontrado: {caminho}")
        spark.read.parquet(str(caminho)).createOrReplaceTempView(nome)
    linhas = spark.sql(CONSULTA_RECEITA_POR_CATEGORIA).collect()
    return [(r["category"], float(r["revenue"])) for r in linhas]


def executar(entrada: Path, saida: Path, spark: SparkSession | None = None) -> list[tuple[str, float]]:
    """Lê o diretório com os Parquet e grava ``revenue_by_category.csv``."""
    diretorio = exigir_diretorio(entrada)
    spark = spark or obter_spark("mf-sql")
    resultado = receita_por_categoria(spark, diretorio)
    write_csv(saida, ["category", "revenue"], ((c, fmt2(r)) for c, r in resultado))
    return resultado
