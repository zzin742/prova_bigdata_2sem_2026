"""Gera os gráficos de ``docs/visualizacao.md`` a partir das saídas do pipeline.

Uso (fora do container da correção; precisa de ``matplotlib``)::

    pip install matplotlib==3.8.4
    python docs/gerar_graficos.py --saidas <dir com dashboard_dataset.csv e event_counts.csv>

Os PNGs vão para ``docs/img/``.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

COR_SERIE = "#257de0"
TEXTO = "#191919"
TEXTO_2 = "#666666"
GRADE = "#e5e5e5"
IMG = Path(__file__).resolve().parent / "img"


def _estilo(ax: plt.Axes) -> None:
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.spines["bottom"].set_color(GRADE)
    ax.tick_params(colors=TEXTO_2, length=0)
    ax.grid(axis="x", color=GRADE, linewidth=0.8)
    ax.set_axisbelow(True)


def _ler(caminho: Path) -> list[dict[str, str]]:
    with caminho.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def grafico_receita(saidas: Path) -> Path:
    """Barras horizontais: receita por categoria, com a participação no rótulo."""
    linhas = sorted(_ler(saidas / "dashboard_dataset.csv"), key=lambda l: int(l["rank"]), reverse=True)
    categorias = [l["category"] for l in linhas]
    receita_mi = [float(l["revenue"]) / 1e6 for l in linhas]
    fig, ax = plt.subplots(figsize=(8, 4), dpi=150)
    barras = ax.barh(categorias, receita_mi, color=COR_SERIE, height=0.6)
    for barra, l in zip(barras, linhas):
        ax.text(barra.get_width() + 0.2, barra.get_y() + barra.get_height() / 2,
                f"R$ {float(l['revenue']) / 1e6:.2f} mi  ({l['pct_share']}%)",
                va="center", fontsize=9, color=TEXTO)
    _estilo(ax)
    ax.set_xlim(0, max(receita_mi) * 1.35)
    ax.set_xlabel("Receita de compras (R$ milhões)", color=TEXTO_2)
    ax.set_title("Receita por categoria: as 5 categorias ficam entre 19,7% e 20,2%",
                 loc="left", fontsize=11, color=TEXTO)
    fig.text(0.01, 0.01, "Fonte: dashboard_dataset.csv (dataset em escala, 5 mi de eventos)",
             fontsize=7, color=TEXTO_2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    destino = IMG / "receita_por_categoria.png"
    fig.savefig(destino)
    plt.close(fig)
    return destino


def grafico_funil(saidas: Path) -> Path:
    """Barras horizontais em ordem de funil: view -> add_to_cart -> purchase."""
    contagem = {l["event_type"]: int(l["count"]) for l in _ler(saidas / "event_counts.csv")}
    etapas = ["view", "add_to_cart", "purchase"]
    rotulos = ["Visualização", "Carrinho", "Compra"]
    valores = [contagem[e] for e in etapas]
    fig, ax = plt.subplots(figsize=(8, 3.4), dpi=150)
    barras = ax.barh(rotulos[::-1], [v / 1e6 for v in valores[::-1]], color=COR_SERIE, height=0.6)
    for barra, v in zip(barras, valores[::-1]):
        pct = v / valores[0] * 100
        ax.text(barra.get_width() + 0.05, barra.get_y() + barra.get_height() / 2,
                f"{v / 1e6:.2f} mi  ({pct:.1f}% das visualizações)", va="center", fontsize=9, color=TEXTO)
    _estilo(ax)
    ax.set_xlim(0, valores[0] / 1e6 * 1.55)
    ax.set_xlabel("Eventos (milhões)", color=TEXTO_2)
    ax.set_title("Funil de eventos: 1 compra para cada 6 visualizações", loc="left", fontsize=11, color=TEXTO)
    fig.text(0.01, 0.01, "Fonte: event_counts.csv (estágio stream, dataset em escala)", fontsize=7, color=TEXTO_2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    destino = IMG / "funil_eventos.png"
    fig.savefig(destino)
    plt.close(fig)
    return destino


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saidas", type=Path, required=True)
    a = p.parse_args()
    IMG.mkdir(parents=True, exist_ok=True)
    for destino in (grafico_receita(a.saidas), grafico_funil(a.saidas)):
        print(f"gravado: {destino}")


if __name__ == "__main__":
    main()
