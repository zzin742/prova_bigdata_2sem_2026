"""Estágio ``nlp``: tokenização e sentimento por léxico com Spark.

- Tokenização: ``RegexTokenizer`` do Spark ML com ``pattern="\\s+"``,
  ``gaps=True`` e ``toLowercase=False`` — equivale a ``str.split()``
  (separa por qualquer espaço em branco e descarta tokens vazios).
- Sentimento: os léxicos viram arrays literais e a contagem usa funções de
  ordem superior (``filter`` + ``array_contains``) do Spark SQL, sem UDF
  Python — o cálculo fica na JVM e escala com o número de reviews.
"""
from __future__ import annotations

from pathlib import Path

from pyspark.ml.feature import RegexTokenizer
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import LongType, StringType, StructField, StructType

from mercadofacil.io_utils import exigir_arquivo, write_csv
from mercadofacil.spark_session import obter_spark

LEXICO_POSITIVO: tuple[str, ...] = tuple(
    "excelente adorei recomendo otima rapida satisfeito perfeito funcionou "
    "bem gostei muito bastante super qualidade".split()
)
LEXICO_NEGATIVO: tuple[str, ...] = tuple(
    "pessimo quebrou nao ruim defeito horrivel decepcionado fraco perda".split()
)

SCHEMA_REVIEWS = StructType(
    [
        StructField("review_id", StringType(), True),
        StructField("product_id", LongType(), True),
        StructField("rating", LongType(), True),
        StructField("text", StringType(), True),
    ]
)


def _contar_no_lexico(coluna_tokens: str, lexico: tuple[str, ...]) -> F.Column:
    lex = F.array(*[F.lit(p) for p in lexico])
    return F.size(F.filter(F.col(coluna_tokens), lambda t: F.array_contains(lex, t)))


def classificar(reviews: DataFrame) -> DataFrame:
    """Adiciona ``tokens`` e ``sentiment`` ao DataFrame de reviews."""
    tokenizador = RegexTokenizer(
        inputCol="texto", outputCol="lista_tokens", pattern=r"\s+", gaps=True, toLowercase=False
    )
    base = reviews.withColumn("texto", F.coalesce(F.col("text"), F.lit("")))
    tokenizado = tokenizador.transform(base)
    contado = (
        tokenizado.withColumn("tokens", F.size("lista_tokens"))
        .withColumn("n_pos", _contar_no_lexico("lista_tokens", LEXICO_POSITIVO))
        .withColumn("n_neg", _contar_no_lexico("lista_tokens", LEXICO_NEGATIVO))
    )
    return contado.withColumn(
        "sentiment",
        F.when(F.col("n_pos") > F.col("n_neg"), "pos")
        .when(F.col("n_neg") > F.col("n_pos"), "neg")
        .otherwise("neu"),
    ).select("review_id", "tokens", "sentiment", "rating")


def sentimento(spark: SparkSession, arquivo: Path) -> list[tuple[str, int, str, int]]:
    """Retorna ``(review_id, tokens, sentiment, rating)`` ordenado por ``review_id``."""
    reviews = spark.read.schema(SCHEMA_REVIEWS).json(str(arquivo))
    linhas = classificar(reviews).orderBy("review_id").collect()
    return [(r["review_id"], int(r["tokens"]), r["sentiment"], r["rating"]) for r in linhas]


def executar(
    entrada: Path, saida: Path, spark: SparkSession | None = None
) -> list[tuple[str, int, str, int]]:
    """Lê ``reviews.jsonl`` e grava ``sentiment.csv`` (``review_id,tokens,sentiment``)."""
    arquivo = exigir_arquivo(entrada, "reviews.jsonl")
    spark = spark or obter_spark("mf-nlp")
    resultado = sentimento(spark, arquivo)
    write_csv(saida, ["review_id", "tokens", "sentiment"], ((r, t, s) for r, t, s, _ in resultado))
    return resultado
