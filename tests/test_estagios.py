"""Testes de contrato: cada estágio via ``run.sh`` comparado a uma referência
independente (pandas/Python puro) calculada sobre a amostra."""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import pytest

from conftest import RAIZ, rodar


def _ler_csv(caminho: Path) -> tuple[list[str], list[list[str]]]:
    texto = caminho.read_bytes().decode("utf-8")
    assert "\r" not in texto, "quebra de linha deve ser \\n"
    linhas = list(csv.reader(texto.splitlines()))
    return linhas[0], linhas[1:]


def _eventos(amostra: Path) -> list[dict]:
    return [json.loads(l) for l in (amostra / "events.jsonl").read_text().splitlines() if l]


@pytest.fixture(scope="module")
def saidas(tmp_path_factory, amostra) -> Path:
    """Roda os estágios encadeados uma vez, a partir de outro diretório (cwd)."""
    d = tmp_path_factory.mktemp("saidas")
    cwd = tmp_path_factory.mktemp("cwd_qualquer")
    passos = [
        ("wordcount", amostra / "titles.txt", "wordcount.csv"),
        ("stream", amostra / "events.jsonl", "event_counts.csv"),
        ("nosql", amostra / "products.json", "catalog_query.json"),
        ("rdd", amostra / "events.jsonl", "revenue_by_user.csv"),
        ("sql", amostra, "revenue_by_category.csv"),
        ("ml", amostra / "features.parquet", "ml_metrics.json"),
        ("nlp", amostra / "reviews.jsonl", "sentiment.csv"),
        ("dw", d / "revenue_by_category.csv", "top_categories.csv"),
        ("viz", d / "top_categories.csv", "dashboard_dataset.csv"),
        ("pipeline", amostra, "pipeline_summary.json"),
    ]
    for estagio, entrada, nome in passos:
        r = rodar(estagio, "--input", str(entrada), "--output", str(d / nome), cwd=cwd)
        assert r.returncode == 0, f"{estagio} falhou:\n{r.stderr}"
        assert (d / nome).is_file()
    return d


def test_wordcount(saidas, amostra) -> None:
    cab, linhas = _ler_csv(saidas / "wordcount.csv")
    assert cab == ["word", "count"]
    c = Counter(p for l in (amostra / "titles.txt").read_text().splitlines() for p in l.split())
    esperado = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    assert [(w, int(n)) for w, n in linhas] == esperado


def test_stream(saidas, amostra) -> None:
    cab, linhas = _ler_csv(saidas / "event_counts.csv")
    assert cab == ["event_type", "count"]
    c = Counter(e["event_type"] for e in _eventos(amostra))
    assert [(t, int(n)) for t, n in linhas] == sorted(c.items())


def test_nosql(saidas) -> None:
    texto = (saidas / "catalog_query.json").read_text(encoding="utf-8")
    obj = json.loads(texto)
    assert list(obj) == sorted(obj)
    assert obj == {"eletronicos": 4, "livros": 3, "moda": 3}


def test_rdd(saidas, amostra) -> None:
    cab, linhas = _ler_csv(saidas / "revenue_by_user.csv")
    assert cab == ["user_id", "revenue"]
    df = pd.DataFrame(_eventos(amostra))
    ref = df[df.event_type == "purchase"].groupby("user_id")["price"].sum().sort_index()
    assert [(int(u), r) for u, r in linhas] == [(int(u), f"{v:.2f}") for u, v in ref.items()]


def test_sql(saidas, amostra) -> None:
    cab, linhas = _ler_csv(saidas / "revenue_by_category.csv")
    assert cab == ["category", "revenue"]
    ev = pd.read_parquet(amostra / "events.parquet")
    pr = pd.read_parquet(amostra / "products.parquet")
    j = ev[ev.event_type == "purchase"].merge(pr[["product_id", "category"]], on="product_id")
    ref = j.groupby("category")["price"].sum().sort_index()
    assert linhas == [[c, f"{v:.2f}"] for c, v in ref.items()]


def test_ml(saidas) -> None:
    obj = json.loads((saidas / "ml_metrics.json").read_text())
    assert list(obj) == ["accuracy"]
    assert isinstance(obj["accuracy"], float) and 0 <= obj["accuracy"] <= 1
    assert obj["accuracy"] == round(obj["accuracy"], 4)


def test_nlp(saidas, amostra) -> None:
    from mercadofacil.stages.nlp import LEXICO_NEGATIVO, LEXICO_POSITIVO

    cab, linhas = _ler_csv(saidas / "sentiment.csv")
    assert cab == ["review_id", "tokens", "sentiment"]
    esperado = []
    for l in (amostra / "reviews.jsonl").read_text().splitlines():
        r = json.loads(l)
        toks = r["text"].split()
        p = sum(t in LEXICO_POSITIVO for t in toks)
        n = sum(t in LEXICO_NEGATIVO for t in toks)
        esperado.append([r["review_id"], str(len(toks)), "pos" if p > n else "neg" if n > p else "neu"])
    assert linhas == sorted(esperado)


def test_dw_e_viz(saidas) -> None:
    cab, top = _ler_csv(saidas / "top_categories.csv")
    assert cab == ["category", "revenue", "rank"]
    _, receita = _ler_csv(saidas / "revenue_by_category.csv")
    ordem = sorted(receita, key=lambda r: (-float(r[1]), r[0]))[:5]
    assert top == [[c, r, str(i)] for i, (c, r) in enumerate(ordem, start=1)]

    cab, dash = _ler_csv(saidas / "dashboard_dataset.csv")
    assert cab == ["category", "revenue", "rank", "pct_share"]
    total = sum(float(r) for _, r, _ in top)
    assert dash == [[c, r, k, f"{float(r) / total * 100:.2f}"] for c, r, k in top]


def test_pipeline(saidas) -> None:
    obj = json.loads((saidas / "pipeline_summary.json").read_text())
    assert set(obj) == {
        "event_counts", "products_por_categoria", "usuarios_com_receita",
        "categorias_ranqueadas", "top_category", "ml_accuracy", "sentiment_counts",
    }
    _, users = _ler_csv(saidas / "revenue_by_user.csv")
    _, top = _ler_csv(saidas / "top_categories.csv")
    _, sent = _ler_csv(saidas / "sentiment.csv")
    assert obj["usuarios_com_receita"] == len(users)
    assert obj["categorias_ranqueadas"] == [c for c, _, _ in top]
    assert obj["top_category"] == top[0][0]
    assert obj["ml_accuracy"] == json.loads((saidas / "ml_metrics.json").read_text())["accuracy"]
    c = Counter(s for _, _, s in sent)
    assert obj["sentiment_counts"] == {k: c.get(k, 0) for k in ("neg", "neu", "pos")}
    assert obj["event_counts"] == {t: int(n) for t, n in _ler_csv(saidas / "event_counts.csv")[1]}


@pytest.mark.parametrize(
    "args",
    [
        ("desconhecido", "--input", "x", "--output", "y"),
        ("rdd", "--input", "/caminho/que/nao/existe.jsonl", "--output", "/tmp/x.csv"),
        ("sql", "--input", str(RAIZ / "data" / "amostra" / "titles.txt"), "--output", "/tmp/x.csv"),
        ("wordcount", "--input", str(RAIZ / "data" / "amostra" / "titles.txt")),
    ],
)
def test_erros_retornam_codigo_diferente_de_zero(args) -> None:
    assert rodar(*args).returncode != 0
