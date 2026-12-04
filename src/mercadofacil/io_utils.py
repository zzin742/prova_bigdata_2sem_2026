"""Utilitários de leitura e escrita comuns aos estágios.

Concentra as regras gerais de saída do enunciado: CSV UTF-8 com separador
``,``, cabeçalho, quebra de linha ``\\n`` e sem índice; JSON UTF-8 com chaves
ordenadas; valores monetários com exatamente duas casas decimais.
"""
from __future__ import annotations

import csv
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Iterable, Sequence


def exigir_arquivo(caminho: str | Path, descricao: str = "entrada") -> Path:
    """Valida que ``caminho`` existe e é um arquivo; devolve o ``Path``."""
    p = Path(caminho)
    if not p.is_file():
        raise FileNotFoundError(f"arquivo de entrada ({descricao}) inexistente: {p}")
    return p


def exigir_diretorio(caminho: str | Path) -> Path:
    """Valida que ``caminho`` existe e é um diretório; devolve o ``Path``."""
    p = Path(caminho)
    if not p.is_dir():
        raise NotADirectoryError(f"diretório de entrada inexistente: {p}")
    return p


def preparar_saida(caminho: str | Path) -> Path:
    """Cria o diretório pai do arquivo de saída, se necessário."""
    p = Path(caminho)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def fmt2(valor: Any) -> str:
    """Formata um número com exatamente 2 casas decimais.

    ``float`` segue ``f"{x:.2f}"``, como pede o enunciado; ``Decimal`` é
    arredondado de forma exata (meio para cima).
    """
    if isinstance(valor, Decimal):
        return str(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return f"{float(valor):.2f}"


def write_csv(caminho: str | Path, cabecalho: Sequence[str], linhas: Iterable[Sequence[Any]]) -> Path:
    """Grava CSV UTF-8, separador ``,``, ``\\n`` e cabeçalho, sem índice.

    Escreve num arquivo temporário e renomeia no fim: quem lê nunca vê um CSV
    pela metade.
    """
    p = preparar_saida(caminho)
    tmp = p.with_name(f".{p.name}.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        escritor = csv.writer(fh, delimiter=",", lineterminator="\n")
        escritor.writerow(cabecalho)
        for linha in linhas:
            escritor.writerow(linha)
    tmp.replace(p)
    return p


def read_csv_dicts(caminho: str | Path) -> list[dict[str, str]]:
    """Lê um CSV com cabeçalho e devolve as linhas como dicionários."""
    p = exigir_arquivo(caminho, Path(caminho).name)
    with p.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_json(caminho: str | Path, objeto: Any) -> Path:
    """Grava JSON UTF-8 com chaves ordenadas e quebra de linha final."""
    p = preparar_saida(caminho)
    tmp = p.with_name(f".{p.name}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(objeto, fh, ensure_ascii=False, sort_keys=True, indent=2)
        fh.write("\n")
    tmp.replace(p)
    return p
