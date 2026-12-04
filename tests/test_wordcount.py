"""Testes do MapReduce do estágio wordcount."""
from __future__ import annotations

from collections import Counter

from hypothesis import given, settings
from hypothesis import strategies as st

from mercadofacil.stages import wordcount


def _referencia(linhas: list[str]) -> list[tuple[str, int]]:
    contagem = Counter(p for l in linhas for p in l.split())
    return sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))


@settings(max_examples=150, deadline=None)
@given(
    st.lists(st.text(alphabet="abc AB\t", max_size=30), max_size=40),
    st.integers(min_value=1, max_value=200),
    st.integers(min_value=1, max_value=5),
)
def test_mapreduce_igual_a_contagem_direta(linhas, tamanho_split, reducers) -> None:
    linhas = [l.replace("\n", " ") for l in linhas]
    obtido = wordcount.contar_palavras(linhas, tamanho_split, reducers, paralelo=False)
    assert obtido == _referencia(linhas)


def test_paralelo_igual_sequencial(amostra) -> None:
    linhas = (amostra / "titles.txt").read_text(encoding="utf-8").splitlines()
    assert wordcount.contar_palavras(linhas, 32, 3, paralelo=True) == _referencia(linhas)


def test_particionador_deterministico() -> None:
    assert [wordcount.particionador("premium", 7) for _ in range(5)] == [
        wordcount.particionador("premium", 7)
    ] * 5


def test_splits_nao_quebram_linhas() -> None:
    linhas = ["a b c", "d", "e f"]
    splits = wordcount.gerar_splits(linhas, 3)
    assert [l for s in splits for l in s] == linhas
