"""Estágio ``viz``: dataset pronto para o dashboard (participação de cada categoria).

O dado já chega agregado (no máximo 5 linhas), então usamos pandas: é o
formato que bibliotecas de gráfico e ferramentas de BI consomem diretamente.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from mercadofacil.io_utils import exigir_arquivo, fmt2, write_csv


def montar_dataset(top: pd.DataFrame) -> pd.DataFrame:
    """Adiciona ``pct_share`` = revenue / soma(revenue) × 100, ordenado por ``rank``."""
    df = top.copy()
    df["revenue"] = df["revenue"].astype(float)
    df["rank"] = df["rank"].astype(int)
    df = df.sort_values("rank", kind="stable").reset_index(drop=True)
    total = float(sum(df["revenue"].tolist()))
    df["pct_share"] = [(r / total * 100) if total else 0.0 for r in df["revenue"]]
    return df[["category", "revenue", "rank", "pct_share"]]


def executar(entrada: Path, saida: Path) -> pd.DataFrame:
    """Lê ``top_categories.csv`` e grava ``dashboard_dataset.csv``."""
    arquivo = exigir_arquivo(entrada, "top_categories.csv")
    top = pd.read_csv(arquivo, dtype={"category": str, "revenue": str, "rank": int})
    df = montar_dataset(top)
    write_csv(
        saida,
        ["category", "revenue", "rank", "pct_share"],
        (
            (row.category, fmt2(row.revenue), int(row.rank), fmt2(row.pct_share))
            for row in df.itertuples(index=False)
        ),
    )
    return df
