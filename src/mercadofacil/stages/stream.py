"""Estágio ``stream``: contagem de eventos por tipo consumida como fluxo.

Desenho (Spark Structured Streaming):

- **Produtor**: lê ``events.jsonl`` e publica os eventos, em ordem, como uma
  sequência de micro-lotes (arquivos numerados) num diretório que faz o papel
  de tópico. É o mesmo contrato de um tópico Kafka particionado por offset:
  append-only, ordenado, consumido incrementalmente.
- **Consumidor**: ``spark.readStream`` com schema explícito e
  ``maxFilesPerTrigger=1`` — cada micro-lote é processado num *trigger*
  separado, e o estado da agregação (contagem por ``event_type``) é mantido
  entre os triggers pelo state store do Spark, com checkpoint.
- **Término**: ``Trigger.AvailableNow`` consome tudo o que já foi publicado e
  encerra a query; a saída é o resultado acumulado (``outputMode=complete``).

Sem Kafka no container (sem rede), a fonte de arquivos é a fonte de streaming
nativa do Spark que não exige serviço externo. Trocar para Kafka é mudar só o
``readStream.format("kafka")`` (ver ``docs/DECISOES.md``).
"""
from __future__ import annotations

import logging
import tempfile
import uuid
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, LongType, StringType, StructField, StructType

from mercadofacil.io_utils import exigir_arquivo, write_csv
from mercadofacil.spark_session import obter_spark

_LOG = logging.getLogger(__name__)

SCHEMA_EVENTOS = StructType(
    [
        StructField("event_id", StringType(), True),
        StructField("user_id", LongType(), True),
        StructField("product_id", LongType(), True),
        StructField("event_type", StringType(), True),
        StructField("price", DoubleType(), True),
        StructField("ts", LongType(), True),
    ]
)

#: Eventos por micro-lote publicado pelo produtor (mínimo).
EVENTOS_POR_LOTE = 20
#: Teto de micro-lotes: em escala (5 milhões de eventos), lotes de 20 eventos
#: virariam 250 mil arquivos e 250 mil triggers, dominados por overhead.
MAX_LOTES = 50


def tamanho_do_lote(total_eventos: int) -> int:
    """Eventos por lote: 20 na amostra; cresce para no máximo ``MAX_LOTES`` lotes."""
    return max(EVENTOS_POR_LOTE, -(-total_eventos // MAX_LOTES))


def produzir_lotes(arquivo: Path, topico: Path, eventos_por_lote: int | None = None) -> int:
    """Publica os eventos do arquivo no "tópico" em micro-lotes ordenados.

    Retorna o número de lotes publicados.
    """
    if eventos_por_lote is None:
        with arquivo.open("r", encoding="utf-8") as fh:
            eventos_por_lote = tamanho_do_lote(sum(1 for linha in fh if linha.strip()))
    topico.mkdir(parents=True, exist_ok=True)
    lote: list[str] = []
    num_lote = 0

    def publicar(linhas: list[str], numero: int) -> None:
        destino = topico / f"lote-{numero:08d}.jsonl"
        tmp = topico / f".lote-{numero:08d}.tmp"
        tmp.write_text("".join(linhas), encoding="utf-8")
        tmp.rename(destino)  # publicação atômica: o consumidor nunca vê lote parcial

    with arquivo.open("r", encoding="utf-8") as fh:
        for linha in fh:
            if not linha.strip():
                continue
            lote.append(linha if linha.endswith("\n") else linha + "\n")
            if len(lote) == eventos_por_lote:
                publicar(lote, num_lote)
                num_lote += 1
                lote = []
    if lote:
        publicar(lote, num_lote)
        num_lote += 1
    return num_lote


def contar_em_fluxo(spark: SparkSession, arquivo: Path) -> list[tuple[str, int]]:
    """Consome os eventos como fluxo e devolve a contagem acumulada por tipo."""
    with tempfile.TemporaryDirectory(prefix="mf-stream-") as tmp:
        tmp_path = Path(tmp)
        topico = tmp_path / "topico-eventos"
        checkpoint = tmp_path / "checkpoint"
        lotes = produzir_lotes(arquivo, topico)
        _LOG.info("stream: %d micro-lotes publicados", lotes)

        fluxo = (
            spark.readStream.schema(SCHEMA_EVENTOS)
            .option("maxFilesPerTrigger", 1)
            .json(str(topico))
        )
        contagem = fluxo.groupBy("event_type").agg(F.count(F.lit(1)).alias("count"))

        nome_query = f"event_counts_{uuid.uuid4().hex[:8]}"
        query = (
            contagem.writeStream.outputMode("complete")
            .format("memory")
            .queryName(nome_query)
            .option("checkpointLocation", str(checkpoint))
            .trigger(availableNow=True)
            .start()
        )
        query.awaitTermination()
        if query.exception() is not None:
            raise RuntimeError(f"falha na query de streaming: {query.exception()}")
        _LOG.info("stream: %d triggers processados", len(query.recentProgress))

        linhas = spark.sql(
            f"SELECT event_type, `count` FROM {nome_query} "
            "WHERE event_type IS NOT NULL ORDER BY event_type"
        ).collect()
        spark.catalog.dropTempView(nome_query)
    return [(r["event_type"], int(r["count"])) for r in linhas]


def executar(entrada: Path, saida: Path, spark: SparkSession | None = None) -> list[tuple[str, int]]:
    """Lê ``events.jsonl`` como fluxo e grava ``event_counts.csv``."""
    arquivo = exigir_arquivo(entrada, "events.jsonl")
    spark = spark or obter_spark("mf-stream")
    resultado = contar_em_fluxo(spark, arquivo)
    write_csv(saida, ["event_type", "count"], resultado)
    return resultado
