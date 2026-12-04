"""Job ETL da MercadoFacil: raw -> silver (+ quarentena) -> gold.

Roda em dois modos com o MESMO código de transformação:

- **AWS Glue 4.0** (``glueetl``, Spark 3.3): argumentos no padrão do Glue
  (``--RAW_PATH s3://.../raw/`` etc.), lidos com ``getResolvedOptions``.
- **Local** (container do Dockerfile, PySpark 3.5): argumentos ``--raw-path``,
  ``--silver-path``, ``--gold-path``, ``--quarentena-path`` apontando para disco.

Camadas (ver ``aws-lab/REGRAS_SILVER.md`` e ``aws-lab/nuvem.md``):

- raw/        arquivos do gerador, sem alteração, um prefixo por entidade
              (raw/events/events.jsonl, raw/products/products.json, ...);
- silver/     Parquet tipado e validado; ``events`` particionado por ``event_type``;
- quarentena/ registros rejeitados, com os campos originais e o ``motivo``;
- gold/       tabelas de negócio agregadas (Parquet).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

_LOG = logging.getLogger("etl_mercadofacil")

EVENT_TYPES = ("view", "add_to_cart", "purchase")
PRECO_MAXIMO = 100_000.0           # teto de sanidade para preço unitário (R$)
TS_MINIMO = 946_684_800            # 2000-01-01T00:00:00Z
TS_MAXIMO = 4_102_444_800          # 2100-01-01T00:00:00Z

COLUNA_CORROMPIDA = "_corrupt_record"


def _schema_texto(campos: tuple[str, ...]) -> StructType:
    """Schema com todos os campos como texto + coluna de registro corrompido.

    Ler tudo como texto primeiro permite distinguir "campo ausente" de
    "tipo inválido" e enviar o valor original para a quarentena.
    """
    return StructType(
        [StructField(c, StringType(), True) for c in campos]
        + [StructField(COLUNA_CORROMPIDA, StringType(), True)]
    )


CAMPOS_EVENTOS = ("event_id", "user_id", "product_id", "event_type", "price", "ts")
CAMPOS_PRODUTOS = ("product_id", "category", "brand", "price", "title")
CAMPOS_REVIEWS = ("review_id", "product_id", "rating", "text")


@dataclass(frozen=True)
class Caminhos:
    raw: str
    silver: str
    gold: str
    quarentena: str


# ---------------------------------------------------------------------------
# Leitura e utilitários de validação
# ---------------------------------------------------------------------------
def ler_raw(spark: SparkSession, caminho: str, campos: tuple[str, ...], multilinha: bool = False) -> DataFrame:
    """Lê JSON/JSONL do raw com schema textual e modo PERMISSIVE."""
    return (
        spark.read.schema(_schema_texto(campos))
        .option("mode", "PERMISSIVE")
        .option("columnNameOfCorruptRecord", COLUNA_CORROMPIDA)
        .option("multiLine", "true" if multilinha else "false")
        .json(caminho)
    )


def _vazio(coluna: str) -> F.Column:
    return F.col(coluna).isNull() | (F.trim(F.col(coluna)) == "")


def _inteiro_invalido(coluna: str) -> F.Column:
    """Texto não vazio que não é um inteiro (ex.: ``"abc"``, ``"1.5"``)."""
    return ~_vazio(coluna) & ~F.trim(F.col(coluna)).rlike(r"^-?\d+$")


def _decimal_invalido(coluna: str) -> F.Column:
    return ~_vazio(coluna) & F.col(coluna).cast("double").isNull()


def aplicar_regras(df: DataFrame, regras: list[tuple[str, F.Column]]) -> DataFrame:
    """Adiciona ``motivo`` = primeira regra violada (ordem importa) ou nulo."""
    motivo = F.lit(None).cast("string")
    for nome, condicao in reversed(regras):
        motivo = F.when(condicao, F.lit(nome)).otherwise(motivo)
    return df.withColumn("motivo", motivo)


def _para_quarentena(df: DataFrame, entidade: str, campos: tuple[str, ...], processado_em: str) -> DataFrame:
    return df.select(
        F.lit(entidade).alias("entidade"),
        F.to_json(F.struct(*[F.col(c) for c in campos])).alias("registro_original"),
        F.col(COLUNA_CORROMPIDA).alias("linha_corrompida"),
        F.col("motivo"),
        F.lit(processado_em).alias("processado_em"),
    )


def _deduplicar(df: DataFrame, chave: str, ordem: list[F.Column]) -> DataFrame:
    """Marca como ``<chave>_duplicado`` todas as ocorrências, exceto a primeira."""
    janela = Window.partitionBy(chave).orderBy(*ordem)
    return df.withColumn("_ordem_dup", F.row_number().over(janela)).withColumn(
        "motivo",
        F.when(F.col("_ordem_dup") > 1, F.lit(f"{chave}_duplicado")).otherwise(F.col("motivo")),
    ).drop("_ordem_dup")


# ---------------------------------------------------------------------------
# Silver
# ---------------------------------------------------------------------------
def silver_produtos(bruto: DataFrame) -> DataFrame:
    regras = [
        ("json_malformado", F.col(COLUNA_CORROMPIDA).isNotNull()),
        ("campo_obrigatorio_nulo", _vazio("product_id") | _vazio("category") | _vazio("price")),
        ("tipo_invalido", _inteiro_invalido("product_id") | _decimal_invalido("price")),
        ("preco_invalido", ~(F.col("price").cast("double") > 0)
         | (F.col("price").cast("double") > PRECO_MAXIMO) | F.isnan(F.col("price").cast("double"))),
    ]
    validado = aplicar_regras(bruto, regras)
    validos = validado.filter(F.col("motivo").isNull())
    dedup = _deduplicar(validos, "product_id", [F.col("price").cast("double"), F.col("title")])
    return validado.filter(F.col("motivo").isNotNull()).unionByName(dedup)


def silver_eventos(bruto: DataFrame, ids_produtos: DataFrame) -> DataFrame:
    """Valida os eventos; ``ids_produtos`` são os ``product_id`` válidos da silver."""
    preco = F.col("price").cast("double")
    ts = F.col("ts").cast("long")
    regras = [
        ("json_malformado", F.col(COLUNA_CORROMPIDA).isNotNull()),
        ("campo_obrigatorio_nulo", F.greatest(*[_vazio(c).cast("int") for c in CAMPOS_EVENTOS]) == 1),
        ("tipo_invalido", _inteiro_invalido("user_id") | _inteiro_invalido("product_id")
         | _inteiro_invalido("ts") | _decimal_invalido("price")),
        ("event_type_fora_do_dominio", ~F.col("event_type").isin(*EVENT_TYPES)),
        ("preco_invalido", ~(preco > 0) | (preco > PRECO_MAXIMO) | F.isnan(preco)),
        ("ts_fora_da_faixa", (ts < TS_MINIMO) | (ts >= TS_MAXIMO)),
        ("produto_inexistente", F.col("_produto_ok").isNull()),
    ]
    com_ref = bruto.join(
        ids_produtos.select(F.col("product_id").cast("string").alias("_pid_ref"),
                            F.lit(True).alias("_produto_ok")),
        F.trim(F.col("product_id")) == F.col("_pid_ref"),
        "left",
    ).drop("_pid_ref")
    validado = aplicar_regras(com_ref, regras).drop("_produto_ok")
    validos = validado.filter(F.col("motivo").isNull())
    dedup = _deduplicar(validos, "event_id", [ts, preco, F.col("user_id").cast("long")])
    return validado.filter(F.col("motivo").isNotNull()).unionByName(dedup)


def silver_reviews(bruto: DataFrame, ids_produtos: DataFrame) -> DataFrame:
    rating = F.col("rating").cast("int")
    regras = [
        ("json_malformado", F.col(COLUNA_CORROMPIDA).isNotNull()),
        ("campo_obrigatorio_nulo", _vazio("review_id") | _vazio("product_id") | _vazio("rating")),
        ("tipo_invalido", _inteiro_invalido("product_id") | _inteiro_invalido("rating")),
        ("rating_fora_da_faixa", ~rating.between(1, 5)),
        ("produto_inexistente", F.col("_produto_ok").isNull()),
    ]
    com_ref = bruto.join(
        ids_produtos.select(F.col("product_id").cast("string").alias("_pid_ref"),
                            F.lit(True).alias("_produto_ok")),
        F.trim(F.col("product_id")) == F.col("_pid_ref"),
        "left",
    ).drop("_pid_ref")
    validado = aplicar_regras(com_ref, regras).drop("_produto_ok")
    validos = validado.filter(F.col("motivo").isNull())
    dedup = _deduplicar(validos, "review_id", [rating, F.col("text")])
    return validado.filter(F.col("motivo").isNotNull()).unionByName(dedup)


def tipar_eventos(df: DataFrame) -> DataFrame:
    return df.select(
        F.trim("event_id").alias("event_id"),
        F.trim("user_id").cast("long").alias("user_id"),
        F.trim("product_id").cast("long").alias("product_id"),
        F.col("event_type"),
        F.col("price").cast("decimal(12,2)").alias("price"),
        F.trim("ts").cast("long").alias("ts"),
        F.to_date(F.from_unixtime(F.trim("ts").cast("long"))).alias("event_date"),
    )


def tipar_produtos(df: DataFrame) -> DataFrame:
    return df.select(
        F.trim("product_id").cast("long").alias("product_id"),
        F.col("category"),
        F.col("brand"),
        F.col("price").cast("decimal(12,2)").alias("price"),
        F.col("title"),
    )


def tipar_reviews(df: DataFrame) -> DataFrame:
    return df.select(
        F.col("review_id"),
        F.trim("product_id").cast("long").alias("product_id"),
        F.trim("rating").cast("int").alias("rating"),
        F.col("text"),
    )


# ---------------------------------------------------------------------------
# Gold
# ---------------------------------------------------------------------------
def gold_receita_por_categoria(eventos: DataFrame, produtos: DataFrame) -> DataFrame:
    """Mesma regra do estágio ``sql``: soma de ``events.price`` das compras por categoria."""
    return (
        eventos.filter(F.col("event_type") == "purchase")
        .join(produtos.select("product_id", "category"), "product_id")
        .groupBy("category")
        .agg(
            F.sum("price").cast("decimal(18,2)").alias("revenue"),
            F.count(F.lit(1)).alias("compras"),
        )
        .orderBy("category")
    )


def gold_funil_por_categoria(eventos: DataFrame, produtos: DataFrame) -> DataFrame:
    """Funil view -> add_to_cart -> purchase por categoria, com taxas de conversão."""
    base = eventos.join(produtos.select("product_id", "category"), "product_id")
    pivot = base.groupBy("category").pivot("event_type", list(EVENT_TYPES)).count().na.fill(0)
    return pivot.select(
        "category",
        F.col("view").alias("views"),
        F.col("add_to_cart").alias("carrinhos"),
        F.col("purchase").alias("compras"),
        F.round(F.col("purchase") / F.col("view") * 100, 2).alias("pct_view_para_compra"),
        F.round(F.col("purchase") / F.col("add_to_cart") * 100, 2).alias("pct_carrinho_para_compra"),
    ).orderBy("category")


def gold_vendas_mensais(eventos: DataFrame) -> DataFrame:
    """Receita, compras e ticket médio por mês (série temporal para o dashboard)."""
    compras = eventos.filter(F.col("event_type") == "purchase")
    return (
        compras.groupBy(F.date_format("event_date", "yyyy-MM").alias("mes"))
        .agg(
            F.sum("price").cast("decimal(18,2)").alias("revenue"),
            F.count(F.lit(1)).alias("compras"),
            F.countDistinct("user_id").alias("compradores"),
        )
        .withColumn("ticket_medio", (F.col("revenue") / F.col("compras")).cast("decimal(12,2)"))
        .orderBy("mes")
    )


def gold_avaliacao_por_categoria(reviews: DataFrame, produtos: DataFrame) -> DataFrame:
    return (
        reviews.join(produtos.select("product_id", "category"), "product_id")
        .groupBy("category")
        .agg(F.count(F.lit(1)).alias("reviews"), F.round(F.avg("rating"), 2).alias("rating_medio"))
        .orderBy("category")
    )


# ---------------------------------------------------------------------------
# Orquestração
# ---------------------------------------------------------------------------
def _juntar(base: str, *partes: str) -> str:
    return "/".join([base.rstrip("/")] + [p.strip("/") for p in partes])


def executar(spark: SparkSession, caminhos: Caminhos, arquivos_saida: int | None = None) -> dict:
    """Executa raw -> silver -> gold e devolve métricas de qualidade."""
    spark.conf.set("spark.sql.ansi.enabled", "false")  # cast inválido vira nulo (Spark 3.3 e 3.5)
    spark.conf.set("spark.sql.sources.partitionOverwriteMode", "static")
    processado_em = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # --- produtos --------------------------------------------------------
    produtos_raw = ler_raw(spark, _juntar(caminhos.raw, "products"), CAMPOS_PRODUTOS, multilinha=True).cache()
    produtos_val = silver_produtos(produtos_raw).cache()
    produtos_ok = tipar_produtos(produtos_val.filter(F.col("motivo").isNull())).cache()

    # --- eventos ---------------------------------------------------------
    eventos_raw = ler_raw(spark, _juntar(caminhos.raw, "events"), CAMPOS_EVENTOS).cache()
    eventos_val = silver_eventos(eventos_raw, produtos_ok.select("product_id")).cache()
    eventos_ok = tipar_eventos(eventos_val.filter(F.col("motivo").isNull()))

    # --- reviews ---------------------------------------------------------
    reviews_raw = ler_raw(spark, _juntar(caminhos.raw, "reviews"), CAMPOS_REVIEWS).cache()
    reviews_val = silver_reviews(reviews_raw, produtos_ok.select("product_id")).cache()
    reviews_ok = tipar_reviews(reviews_val.filter(F.col("motivo").isNull()))

    def _gravar(df: DataFrame, caminho: str, particao: str | None = None) -> None:
        if arquivos_saida:
            df = df.repartition(arquivos_saida, particao) if particao else df.coalesce(arquivos_saida)
        escritor = df.write.mode("overwrite").option("compression", "snappy")
        if particao:
            escritor = escritor.partitionBy(particao)
        escritor.parquet(caminho)

    # Silver
    _gravar(produtos_ok, _juntar(caminhos.silver, "products"))
    _gravar(eventos_ok, _juntar(caminhos.silver, "events"), particao="event_type")
    _gravar(reviews_ok, _juntar(caminhos.silver, "reviews"))

    # Quarentena (todas as entidades numa tabela, particionada por entidade)
    quarentena = (
        _para_quarentena(produtos_val.filter(F.col("motivo").isNotNull()), "products", CAMPOS_PRODUTOS, processado_em)
        .unionByName(_para_quarentena(eventos_val.filter(F.col("motivo").isNotNull()), "events", CAMPOS_EVENTOS, processado_em))
        .unionByName(_para_quarentena(reviews_val.filter(F.col("motivo").isNotNull()), "reviews", CAMPOS_REVIEWS, processado_em))
    )
    quarentena = quarentena.cache()
    # Métricas calculadas ANTES de gravar: com dados limpos a quarentena fica
    # vazia e não haveria arquivo Parquet para reler.
    quarentena_por_motivo = {
        f"{r['entidade']}:{r['motivo']}": r["n"]
        for r in quarentena.groupBy("entidade", "motivo").agg(F.count(F.lit(1)).alias("n")).collect()
    }
    quarentena.coalesce(1).write.mode("overwrite").partitionBy("entidade").parquet(caminhos.quarentena)

    # Gold: lê de volta a silver (fonte de verdade tipada, já particionada)
    ev = spark.read.parquet(_juntar(caminhos.silver, "events"))
    pr = spark.read.parquet(_juntar(caminhos.silver, "products"))
    rv = spark.read.parquet(_juntar(caminhos.silver, "reviews"))
    golds = {
        "receita_por_categoria": gold_receita_por_categoria(ev, pr),
        "funil_por_categoria": gold_funil_por_categoria(ev, pr),
        "vendas_mensais": gold_vendas_mensais(ev),
        "avaliacao_por_categoria": gold_avaliacao_por_categoria(rv, pr),
    }
    for nome, df in golds.items():
        df.coalesce(1).write.mode("overwrite").parquet(_juntar(caminhos.gold, nome))

    metricas = {
        "processado_em": processado_em,
        "events_raw": eventos_raw.count(),
        "events_silver": ev.count(),
        "products_raw": produtos_raw.count(),
        "products_silver": pr.count(),
        "reviews_raw": reviews_raw.count(),
        "reviews_silver": rv.count(),
        "quarentena_por_motivo": quarentena_por_motivo,
    }
    _LOG.info("métricas de qualidade: %s", json.dumps(metricas, sort_keys=True))
    return metricas


def _args_glue(argv: list[str]) -> tuple[str, Caminhos]:
    from awsglue.utils import getResolvedOptions  # type: ignore[import-not-found]

    a = getResolvedOptions(argv, ["JOB_NAME", "RAW_PATH", "SILVER_PATH", "GOLD_PATH", "QUARENTENA_PATH"])
    return a["JOB_NAME"], Caminhos(a["RAW_PATH"], a["SILVER_PATH"], a["GOLD_PATH"], a["QUARENTENA_PATH"])


def _args_local(argv: list[str]) -> tuple[Caminhos, int | None]:
    p = argparse.ArgumentParser(description="Job ETL MercadoFacil (modo local)")
    p.add_argument("--raw-path", required=True)
    p.add_argument("--silver-path", required=True)
    p.add_argument("--gold-path", required=True)
    p.add_argument("--quarentena-path", required=True)
    p.add_argument("--arquivos-saida", type=int, default=1,
                   help="nº de arquivos por tabela (local: 1; Glue: automático)")
    a = p.parse_args(argv)
    return Caminhos(a.raw_path, a.silver_path, a.gold_path, a.quarentena_path), a.arquivos_saida


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(name)s: %(message)s")
    em_glue = "--JOB_NAME" in argv  # o Glue sempre injeta --JOB_NAME
    if em_glue:
        from awsglue.context import GlueContext  # type: ignore[import-not-found]
        from awsglue.job import Job  # type: ignore[import-not-found]
        from pyspark.context import SparkContext

        nome_job, caminhos = _args_glue(argv)
        glue = GlueContext(SparkContext.getOrCreate())
        spark = glue.spark_session
        job = Job(glue)
        job.init(nome_job, {})
        executar(spark, caminhos)
        job.commit()
    else:
        caminhos, arquivos = _args_local(argv[1:])
        spark = (
            SparkSession.builder.appName("etl-mercadofacil-local")
            .master("local[*]")
            .config("spark.ui.enabled", "false")
            .config("spark.ui.showConsoleProgress", "false")
            .config("spark.driver.host", "127.0.0.1")
            .config("spark.driver.bindAddress", "127.0.0.1")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "8")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("ERROR")
        metricas = executar(spark, caminhos, arquivos_saida=arquivos)
        print(json.dumps(metricas, indent=2, sort_keys=True))
        spark.stop()
    return 0


if __name__ == "__main__":
    codigo = main(sys.argv)
    if "--JOB_NAME" not in sys.argv:
        sys.exit(codigo)