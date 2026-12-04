"""Testes do job ETL (aws-lab/job) em modo local, sem AWS."""
from __future__ import annotations

import importlib.util
import subprocess
import sys

import pandas as pd
import pytest

from conftest import RAIZ


def _carregar_modulo(nome: str, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo  # dataclasses precisa do módulo registrado
    spec.loader.exec_module(modulo)
    return modulo


etl = _carregar_modulo("etl_mercadofacil", RAIZ / "aws-lab" / "job" / "etl_mercadofacil.py")


@pytest.fixture(scope="module")
def execucao(tmp_path_factory, spark):
    base = tmp_path_factory.mktemp("job")
    py = sys.executable
    subprocess.run(
        [py, str(RAIZ / "gerar_dados.py"), "--modo", "escala", "--seed", "42", "--volume", "3000",
         "--saida", str(base / "limpo"), "--formatos", "events.jsonl", "products.json",
         "reviews.jsonl", "events.parquet", "products.parquet"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [py, str(RAIZ / "aws-lab" / "scripts" / "injetar_sujeira.py"),
         "--origem", str(base / "limpo"), "--destino", str(base / "raw")],
        check=True, capture_output=True,
    )
    caminhos = etl.Caminhos(str(base / "raw"), str(base / "silver"), str(base / "gold"),
                            str(base / "quarentena"))
    metricas = etl.executar(spark, caminhos, arquivos_saida=1)
    return base, metricas


def test_quarentena_um_registro_por_regra(execucao) -> None:
    base, metricas = execucao
    q = pd.read_parquet(base / "quarentena")
    obtido = q.groupby(["entidade", "motivo"], observed=True).size().to_dict()
    assert obtido == {
        ("events", "campo_obrigatorio_nulo"): 1,
        ("events", "event_id_duplicado"): 1,
        ("events", "event_type_fora_do_dominio"): 1,
        ("events", "json_malformado"): 1,
        ("events", "preco_invalido"): 1,
        ("events", "produto_inexistente"): 1,
        ("events", "tipo_invalido"): 1,
        ("events", "ts_fora_da_faixa"): 1,
        ("products", "preco_invalido"): 1,
        ("reviews", "rating_fora_da_faixa"): 1,
    }
    assert metricas["events_silver"] == 3000


def test_silver_tipada_e_sem_duplicatas(execucao) -> None:
    base, _ = execucao
    ev = pd.read_parquet(base / "silver" / "events")
    assert ev["event_id"].is_unique
    assert set(ev["event_type"].astype(str)) <= {"view", "add_to_cart", "purchase"}
    assert (ev["price"].astype(float) > 0).all()
    assert str(ev["user_id"].dtype) == "int64"


def test_gold_receita_igual_ao_estagio_sql(execucao, spark) -> None:
    """A gold usa a mesma regra do estágio sql: os valores precisam coincidir."""
    from mercadofacil.stages import sql as estagio_sql

    base, _ = execucao
    gold = pd.read_parquet(base / "gold" / "receita_por_categoria")
    gold_fmt = [(c, f"{float(r):.2f}") for c, r in zip(gold["category"], gold["revenue"])]
    ref = estagio_sql.receita_por_categoria(spark, base / "limpo")
    assert gold_fmt == [(c, f"{r:.2f}") for c, r in ref]
