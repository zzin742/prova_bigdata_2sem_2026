"""Estágio ``ml``: árvore de decisão para prever conversão (``converteu``).

A configuração é a exigida pelo enunciado, para o resultado ser reproduzível.
``event_type_idx`` fica de fora: ela é o próprio rótulo codificado
(``converteu == 1`` sse ``event_type_idx == 2``), ou seja, vazamento de alvo.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier

from mercadofacil.io_utils import exigir_arquivo, write_json

FEATURES: list[str] = ["price", "price_ratio", "user_bucket"]
ROTULO = "converteu"


def treinar_e_avaliar(df: pd.DataFrame) -> float:
    """Treina a árvore e devolve a acurácia de teste arredondada em 4 casas."""
    faltando = [c for c in FEATURES + [ROTULO] if c not in df.columns]
    if faltando:
        raise ValueError(f"colunas ausentes em features.parquet: {faltando}")
    X = df[FEATURES]
    y = df[ROTULO]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.3, random_state=42, shuffle=True
    )
    modelo = DecisionTreeClassifier(random_state=42)
    modelo.fit(X_train, y_train)
    return round(float(accuracy_score(y_test, modelo.predict(X_test))), 4)


def executar(entrada: Path, saida: Path) -> float:
    """Lê ``features.parquet`` e grava ``ml_metrics.json``."""
    arquivo = exigir_arquivo(entrada, "features.parquet")
    acuracia = treinar_e_avaliar(pd.read_parquet(arquivo))
    write_json(saida, {"accuracy": acuracia})
    return acuracia
