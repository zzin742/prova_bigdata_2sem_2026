"""Estágio ``pipeline``: executa os estágios em sequência e resume os resultados.

Fluxo (as saídas de cada estágio são gravadas e relidas, como no encadeamento
da correção):

    titles.txt      -> wordcount -> wordcount.csv
    events.jsonl    -> stream    -> event_counts.csv
    products.json   -> nosql     -> catalog_query.json
    events.jsonl    -> rdd       -> revenue_by_user.csv
    *.parquet       -> sql       -> revenue_by_category.csv -> dw -> top_categories.csv
                                                            -> viz -> dashboard_dataset.csv
    features.parquet-> ml        -> ml_metrics.json
    reviews.jsonl   -> nlp       -> sentiment.csv

Uma única SparkSession é compartilhada por todos os estágios Spark.
Com ``--artefatos <dir>``, as saídas intermediárias ficam nesse diretório
(prontas para a API); sem ele, vão para um diretório temporário.
"""
from __future__ import annotations

import json
import logging
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from mercadofacil.io_utils import exigir_diretorio, read_csv_dicts, write_json
from mercadofacil.spark_session import obter_spark
from mercadofacil.stages import dw, ml, nlp, nosql, rdd, sql, stream, viz, wordcount

_LOG = logging.getLogger(__name__)

ARQUIVOS_ENTRADA = (
    "titles.txt",
    "events.jsonl",
    "events.parquet",
    "products.json",
    "products.parquet",
    "reviews.jsonl",
    "features.parquet",
)


def executar_estagios(entrada: Path, artefatos: Path) -> dict[str, Any]:
    """Roda os estágios gravando as saídas em ``artefatos`` e monta o resumo."""
    faltando = [a for a in ARQUIVOS_ENTRADA if not (entrada / a).exists()]
    if faltando:
        raise FileNotFoundError(f"arquivos ausentes no diretório bruto {entrada}: {faltando}")
    artefatos.mkdir(parents=True, exist_ok=True)
    spark = obter_spark("mf-pipeline")

    wordcount.executar(entrada / "titles.txt", artefatos / "wordcount.csv")
    stream.executar(entrada / "events.jsonl", artefatos / "event_counts.csv", spark=spark)
    nosql.executar(entrada / "products.json", artefatos / "catalog_query.json")
    rdd.executar(entrada / "events.jsonl", artefatos / "revenue_by_user.csv", spark=spark)
    sql.executar(entrada, artefatos / "revenue_by_category.csv", spark=spark)
    dw.executar(artefatos / "revenue_by_category.csv", artefatos / "top_categories.csv", spark=spark)
    viz.executar(artefatos / "top_categories.csv", artefatos / "dashboard_dataset.csv")
    ml.executar(entrada / "features.parquet", artefatos / "ml_metrics.json")
    nlp.executar(entrada / "reviews.jsonl", artefatos / "sentiment.csv", spark=spark)

    return montar_resumo(artefatos)


def montar_resumo(artefatos: Path) -> dict[str, Any]:
    """Monta ``pipeline_summary.json`` a partir dos arquivos gravados pelos estágios."""
    event_counts = {
        linha["event_type"]: int(linha["count"])
        for linha in read_csv_dicts(artefatos / "event_counts.csv")
    }
    produtos_por_categoria = json.loads(
        (artefatos / "catalog_query.json").read_text(encoding="utf-8")
    )
    usuarios_com_receita = len(read_csv_dicts(artefatos / "revenue_by_user.csv"))
    ranking = sorted(
        read_csv_dicts(artefatos / "top_categories.csv"), key=lambda l: int(l["rank"])
    )
    categorias_ranqueadas = [linha["category"] for linha in ranking]
    ml_accuracy = float(
        json.loads((artefatos / "ml_metrics.json").read_text(encoding="utf-8"))["accuracy"]
    )
    contagem_sent = Counter(l["sentiment"] for l in read_csv_dicts(artefatos / "sentiment.csv"))

    return {
        "categorias_ranqueadas": categorias_ranqueadas,
        "event_counts": event_counts,
        "ml_accuracy": ml_accuracy,
        "products_por_categoria": produtos_por_categoria,
        "sentiment_counts": {k: int(contagem_sent.get(k, 0)) for k in ("neg", "neu", "pos")},
        "top_category": categorias_ranqueadas[0] if categorias_ranqueadas else None,
        "usuarios_com_receita": usuarios_com_receita,
    }


def executar(entrada: Path, saida: Path, artefatos: Path | None = None) -> dict[str, Any]:
    """Executa o pipeline sobre o diretório bruto e grava ``pipeline_summary.json``."""
    diretorio = exigir_diretorio(entrada)
    if artefatos is not None:
        resumo = executar_estagios(diretorio, Path(artefatos))
        write_json(Path(artefatos) / "pipeline_summary.json", resumo)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="mf-pipeline-"))
        try:
            resumo = executar_estagios(diretorio, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    write_json(saida, resumo)
    return resumo
