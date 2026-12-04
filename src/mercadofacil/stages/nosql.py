"""Estágio ``nosql``: catálogo modelado como coleção de documentos.

Modelo escolhido: **documentos** (estilo MongoDB). Cada produto é um documento
autocontido ``{product_id, category, brand, price, title}`` numa coleção
``catalogo``, com ``product_id`` como ``_id``. A contagem por categoria é uma
**pipeline de agregação** (``$group`` + ``$sum`` + ``$sort``), executada pelo
mini-motor de documentos deste módulo (sem servidor externo, pois o container
roda sem rede).

Também implementa o *parser* e o *printer* do catálogo com a propriedade de
round-trip ``parse(print(parse(x))) == parse(x)`` (testada em
``tests/test_nosql.py`` com Hypothesis).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterable

from mercadofacil.io_utils import exigir_arquivo, write_json

#: Ordem canônica dos campos de um produto.
CAMPOS_PRODUTO: tuple[str, ...] = ("product_id", "category", "brand", "price", "title")

Documento = dict[str, Any]


# ---------------------------------------------------------------------------
# Parser e printer (round-trip)
# ---------------------------------------------------------------------------
def normalizar_produto(bruto: dict[str, Any]) -> Documento:
    """Normaliza um produto: ``product_id`` -> int, ``price`` -> float, ordem fixa."""
    faltando = [c for c in CAMPOS_PRODUTO if c not in bruto]
    if faltando:
        raise ValueError(f"produto sem os campos obrigatórios: {faltando}")
    pid = bruto["product_id"]
    if isinstance(pid, float):
        if not pid.is_integer():
            raise ValueError(f"product_id não inteiro: {pid!r}")
        pid = int(pid)
    return {
        "product_id": int(pid),
        "category": str(bruto["category"]),
        "brand": str(bruto["brand"]),
        "price": float(bruto["price"]),
        "title": str(bruto["title"]),
    }


def parse(texto: str) -> list[Documento]:
    """Converte o texto JSON do catálogo (array de produtos) em documentos normalizados."""
    dados = json.loads(texto)
    if not isinstance(dados, list):
        raise ValueError("o catálogo deve ser um array JSON de produtos")
    return [normalizar_produto(item) for item in dados]


def print_catalogo(documentos: Iterable[Documento]) -> str:
    """Serializa os documentos no formato do catálogo (array JSON, ordem de campos fixa)."""
    ordenados = [{c: doc[c] for c in CAMPOS_PRODUTO} for doc in documentos]
    return json.dumps(ordenados, ensure_ascii=False, indent=2) + "\n"


# ---------------------------------------------------------------------------
# Mini-motor de documentos
# ---------------------------------------------------------------------------
def _valor_campo(doc: Documento, expressao: Any) -> Any:
    """Resolve uma expressão de campo (``"$campo"``) ou literal."""
    if isinstance(expressao, str) and expressao.startswith("$"):
        valor: Any = doc
        for parte in expressao[1:].split("."):
            valor = valor.get(parte) if isinstance(valor, dict) else None
        return valor
    return expressao


class Colecao:
    """Coleção de documentos indexada por ``_id`` com pipeline de agregação."""

    def __init__(self, nome: str) -> None:
        self.nome = nome
        self._docs: dict[Any, Documento] = {}

    def insert_many(self, documentos: Iterable[Documento], chave: str = "product_id") -> int:
        """Insere documentos usando ``chave`` como ``_id`` (chave duplicada é erro)."""
        inseridos = 0
        for doc in documentos:
            _id = doc[chave]
            if _id in self._docs:
                raise KeyError(f"_id duplicado na coleção {self.nome}: {_id}")
            self._docs[_id] = {"_id": _id, **copy.deepcopy(doc)}
            inseridos += 1
        return inseridos

    def find(self, filtro: dict[str, Any] | None = None) -> list[Documento]:
        """Busca por igualdade de campos (subset suficiente para o catálogo)."""
        filtro = filtro or {}
        return [
            copy.deepcopy(d)
            for d in self._docs.values()
            if all(d.get(k) == v for k, v in filtro.items())
        ]

    def count_documents(self) -> int:
        return len(self._docs)

    def aggregate(self, pipeline: list[dict[str, Any]]) -> list[Documento]:
        """Executa uma pipeline com os estágios ``$match``, ``$group``, ``$sort``."""
        resultado = [copy.deepcopy(d) for d in self._docs.values()]
        for estagio in pipeline:
            (operador, especificacao), = estagio.items()
            if operador == "$match":
                resultado = [
                    d for d in resultado if all(d.get(k) == v for k, v in especificacao.items())
                ]
            elif operador == "$group":
                resultado = self._group(resultado, especificacao)
            elif operador == "$sort":
                for campo, direcao in reversed(list(especificacao.items())):
                    resultado.sort(key=lambda d, c=campo: d[c], reverse=direcao == -1)
            else:
                raise ValueError(f"estágio de agregação não suportado: {operador}")
        return resultado

    @staticmethod
    def _group(docs: list[Documento], especificacao: dict[str, Any]) -> list[Documento]:
        expr_id = especificacao["_id"]
        acumuladores = {k: v for k, v in especificacao.items() if k != "_id"}
        grupos: dict[Any, Documento] = {}
        for doc in docs:
            chave = _valor_campo(doc, expr_id)
            grupo = grupos.setdefault(chave, {"_id": chave, **{k: 0 for k in acumuladores}})
            for campo, acc in acumuladores.items():
                (op, expr), = acc.items()
                if op != "$sum":
                    raise ValueError(f"acumulador não suportado: {op}")
                grupo[campo] += _valor_campo(doc, expr)
        return list(grupos.values())


#: Consulta de negócio: quantidade de produtos por categoria.
PIPELINE_PRODUTOS_POR_CATEGORIA: list[dict[str, Any]] = [
    {"$group": {"_id": "$category", "quantidade": {"$sum": 1}}},
    {"$sort": {"_id": 1}},
]


def produtos_por_categoria(documentos: list[Documento]) -> dict[str, int]:
    """Carrega o catálogo na coleção e executa a agregação por categoria."""
    catalogo = Colecao("catalogo")
    catalogo.insert_many(documentos)
    agregado = catalogo.aggregate(PIPELINE_PRODUTOS_POR_CATEGORIA)
    return {g["_id"]: int(g["quantidade"]) for g in agregado}


def executar(entrada: Path, saida: Path) -> dict[str, int]:
    """Lê ``products.json`` e grava ``catalog_query.json``."""
    arquivo = exigir_arquivo(entrada, "products.json")
    documentos = parse(arquivo.read_text(encoding="utf-8"))
    resultado = produtos_por_categoria(documentos)
    write_json(saida, resultado)
    return resultado
