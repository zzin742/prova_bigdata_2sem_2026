"""Estágio ``wordcount``: contagem de palavras no paradigma MapReduce.

As etapas do MapReduce (Hadoop) estão explícitas e separadas:

1. **Input split** — o arquivo é dividido em *splits* (análogo aos blocos do
   HDFS); cada split é atribuído a uma tarefa de map.
2. **Map** — cada mapper lê só o seu split e emite pares ``(palavra, 1)``.
3. **Combine** — agregação local na saída do mapper (reduz o tráfego do shuffle).
4. **Partition** — cada par vai para um reducer por ``hash(chave) % R``.
   Usamos CRC32 (determinístico) e não ``hash()`` do Python, que é aleatório
   por processo (PYTHONHASHSEED) e quebraria a reprodutibilidade.
5. **Shuffle & sort** — cada reducer recebe as suas partições, ordenadas por chave.
6. **Reduce** — soma as contagens de cada chave.

Mappers e reducers rodam em processos separados (``ProcessPoolExecutor``),
sem memória compartilhada: a única comunicação é pelos pares intermediários,
como entre nós de um cluster Hadoop.
"""
from __future__ import annotations

import logging
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from typing import Iterable, Iterator

from mercadofacil.io_utils import exigir_arquivo, write_csv

_LOG = logging.getLogger(__name__)

Par = tuple[str, int]

#: Tamanho alvo de um split em bytes (na amostra, poucos splits; em escala,
#: seria o tamanho do bloco HDFS, 128 MB).
TAMANHO_SPLIT_PADRAO = 64
NUM_REDUCERS_PADRAO = 3
MAX_WORKERS = 4
MAX_SPLITS = 16


# ---------------------------------------------------------------------------
# 1. Input split
# ---------------------------------------------------------------------------
def gerar_splits(linhas: list[str], tamanho_split: int) -> list[list[str]]:
    """Divide as linhas em splits de ~``tamanho_split`` bytes sem quebrar linhas.

    Como no Hadoop (``TextInputFormat``), um registro (linha) nunca é partido
    entre dois splits.
    """
    splits: list[list[str]] = []
    atual: list[str] = []
    bytes_atual = 0
    for linha in linhas:
        atual.append(linha)
        bytes_atual += len(linha.encode("utf-8")) + 1
        if bytes_atual >= tamanho_split:
            splits.append(atual)
            atual, bytes_atual = [], 0
    if atual:
        splits.append(atual)
    return splits


# ---------------------------------------------------------------------------
# 2. Map
# ---------------------------------------------------------------------------
def mapper(linha: str) -> Iterator[Par]:
    """Função map: emite ``(palavra, 1)`` para cada token (``str.split()``)."""
    for palavra in linha.split():
        yield palavra, 1


# ---------------------------------------------------------------------------
# 3. Combine (reduce local no lado do map)
# ---------------------------------------------------------------------------
def combiner(pares: Iterable[Par]) -> dict[str, int]:
    """Soma localmente as contagens emitidas por um mapper."""
    parcial: dict[str, int] = defaultdict(int)
    for palavra, valor in pares:
        parcial[palavra] += valor
    return parcial


# ---------------------------------------------------------------------------
# 4. Partition
# ---------------------------------------------------------------------------
def particionador(chave: str, num_reducers: int) -> int:
    """Escolhe o reducer da chave de forma determinística (CRC32)."""
    return zlib.crc32(chave.encode("utf-8")) % num_reducers


def tarefa_map(split: list[str], num_reducers: int) -> list[list[Par]]:
    """Executa map + combine + partition sobre um split (roda num processo)."""
    pares = (par for linha in split for par in mapper(linha))
    combinados = combiner(pares)
    particoes: list[list[Par]] = [[] for _ in range(num_reducers)]
    for palavra, contagem in combinados.items():
        particoes[particionador(palavra, num_reducers)].append((palavra, contagem))
    return particoes


# ---------------------------------------------------------------------------
# 5. Shuffle & sort
# ---------------------------------------------------------------------------
def shuffle_sort(saidas_map: list[list[list[Par]]], num_reducers: int) -> list[list[Par]]:
    """Agrupa a partição ``r`` de todos os mappers e ordena por chave."""
    entradas: list[list[Par]] = []
    for r in range(num_reducers):
        recebidos = [par for saida in saidas_map for par in saida[r]]
        recebidos.sort(key=itemgetter(0))
        entradas.append(recebidos)
    return entradas


# ---------------------------------------------------------------------------
# 6. Reduce
# ---------------------------------------------------------------------------
def reducer(chave: str, valores: Iterable[int]) -> Par:
    """Função reduce: soma todos os valores de uma chave."""
    return chave, sum(valores)


def tarefa_reduce(entrada_ordenada: list[Par]) -> list[Par]:
    """Aplica o reducer a cada grupo de chave (entrada já ordenada)."""
    return [
        reducer(chave, (valor for _, valor in grupo))
        for chave, grupo in groupby(entrada_ordenada, key=itemgetter(0))
    ]


def contar_palavras(
    linhas: list[str],
    tamanho_split: int = TAMANHO_SPLIT_PADRAO,
    num_reducers: int = NUM_REDUCERS_PADRAO,
    paralelo: bool = True,
) -> list[Par]:
    """Executa o job MapReduce completo e devolve ``(palavra, contagem)`` ordenado.

    Ordenação final: ``count`` decrescente e, em empate, ``word`` crescente.
    """
    # Como no Hadoop, o nº de mappers acompanha o volume: o split mínimo é
    # ``tamanho_split``, mas em arquivos grandes ele cresce para no máximo
    # MAX_SPLITS splits (evita milhares de tarefas minúsculas).
    total_bytes = sum(len(l.encode("utf-8")) + 1 for l in linhas)
    tamanho_split = max(tamanho_split, -(-total_bytes // MAX_SPLITS))
    splits = gerar_splits(linhas, tamanho_split)
    _LOG.info("wordcount: %d splits, %d reducers", len(splits), num_reducers)

    if paralelo and len(splits) > 1:
        workers = min(MAX_WORKERS, len(splits))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            saidas_map = list(pool.map(tarefa_map, splits, [num_reducers] * len(splits)))
            entradas_reduce = shuffle_sort(saidas_map, num_reducers)
            saidas_reduce = list(pool.map(tarefa_reduce, entradas_reduce))
    else:
        saidas_map = [tarefa_map(s, num_reducers) for s in splits]
        entradas_reduce = shuffle_sort(saidas_map, num_reducers)
        saidas_reduce = [tarefa_reduce(e) for e in entradas_reduce]

    resultado = [par for saida in saidas_reduce for par in saida]
    resultado.sort(key=lambda par: (-par[1], par[0]))
    return resultado


def executar(entrada: Path, saida: Path) -> None:
    """Lê ``titles.txt`` e grava ``wordcount.csv`` (``word,count``)."""
    arquivo = exigir_arquivo(entrada, "titles.txt")
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    resultado = contar_palavras(linhas)
    write_csv(saida, ["word", "count"], resultado)
