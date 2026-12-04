"""Testes do estágio nosql, incluindo a propriedade de round-trip (Hypothesis)."""
from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st

from mercadofacil.stages import nosql

# Produtos "brutos" variados: product_id como int, float inteiro ou string;
# price como int, float ou string numérica; textos unicode arbitrários.
_pid = st.integers(min_value=0, max_value=10**9)
_produto_bruto = st.fixed_dictionaries(
    {
        "product_id": st.one_of(_pid, _pid.map(float), _pid.map(str)),
        "category": st.text(max_size=20),
        "brand": st.text(max_size=20),
        "price": st.one_of(
            st.integers(min_value=-10**6, max_value=10**6),
            st.floats(allow_nan=False, allow_infinity=False, width=64),
            st.decimals(min_value=0, max_value=10**6, places=2, allow_nan=False,
                        allow_infinity=False).map(str),
        ),
        "title": st.text(max_size=40),
    }
)
# Ordem de chaves embaralhada na entrada, para provar que o parser a normaliza.
_catalogo_texto = st.lists(_produto_bruto, max_size=15).flatmap(
    lambda produtos: st.permutations(list(nosql.CAMPOS_PRODUTO)).map(
        lambda ordem: json.dumps([{k: p[k] for k in ordem} for p in produtos])
    )
)


@settings(max_examples=300, deadline=None)
@given(_catalogo_texto)
def test_round_trip_parse_print_parse(texto: str) -> None:
    """parse(print(parse(x))) == parse(x)."""
    uma_vez = nosql.parse(texto)
    assert nosql.parse(nosql.print_catalogo(uma_vez)) == uma_vez


@settings(max_examples=100, deadline=None)
@given(_catalogo_texto)
def test_parser_normaliza_tipos_e_ordem(texto: str) -> None:
    for doc in nosql.parse(texto):
        assert list(doc) == list(nosql.CAMPOS_PRODUTO)
        assert type(doc["product_id"]) is int
        assert type(doc["price"]) is float


def test_round_trip_na_amostra(amostra) -> None:
    texto = (amostra / "products.json").read_text(encoding="utf-8")
    uma_vez = nosql.parse(texto)
    assert nosql.parse(nosql.print_catalogo(uma_vez)) == uma_vez
    # O printer reproduz o arquivo original byte a byte.
    assert nosql.print_catalogo(uma_vez) == texto


def test_agregacao_por_categoria(amostra) -> None:
    docs = nosql.parse((amostra / "products.json").read_text(encoding="utf-8"))
    esperado: dict[str, int] = {}
    for d in docs:
        esperado[d["category"]] = esperado.get(d["category"], 0) + 1
    assert nosql.produtos_por_categoria(docs) == dict(sorted(esperado.items()))


def test_colecao_rejeita_id_duplicado() -> None:
    col = nosql.Colecao("c")
    doc = {"product_id": 1, "category": "a", "brand": "b", "price": 1.0, "title": "t"}
    col.insert_many([doc])
    try:
        col.insert_many([doc])
    except KeyError:
        return
    raise AssertionError("esperava KeyError para _id duplicado")
