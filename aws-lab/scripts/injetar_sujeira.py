"""Cria uma cópia "suja" do raw para exercitar as regras da silver localmente.

O gerador produz dados limpos; para provar que cada regra de validação e a
quarentena funcionam, este script copia o raw e acrescenta registros
inválidos conhecidos (um por regra), sem tocar nos arquivos originais.

A cópia segue o mesmo layout do bucket: um prefixo por entidade
(``raw/events/events.jsonl``, ``raw/products/products.json`` ...).

Uso:
    python aws-lab/scripts/injetar_sujeira.py --origem <raw_limpo> --destino <raw_sujo>
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

EVENTOS_SUJOS = [
    '{"event_id": "evt-sujo-01", "user_id": 1001, "product_id": 2000, "event_type": "view"',  # json_malformado
    json.dumps({"event_id": "evt-sujo-02", "user_id": None, "product_id": 2000,
                "event_type": "view", "price": 10.0, "ts": 1704067200}),                    # campo_obrigatorio_nulo
    json.dumps({"event_id": "evt-sujo-03", "user_id": "abc", "product_id": 2000,
                "event_type": "view", "price": 10.0, "ts": 1704067200}),                    # tipo_invalido
    json.dumps({"event_id": "evt-sujo-04", "user_id": 1001, "product_id": 2000,
                "event_type": "refund", "price": 10.0, "ts": 1704067200}),                  # event_type_fora_do_dominio
    json.dumps({"event_id": "evt-sujo-05", "user_id": 1001, "product_id": 2000,
                "event_type": "purchase", "price": -5.0, "ts": 1704067200}),                # preco_invalido
    json.dumps({"event_id": "evt-sujo-06", "user_id": 1001, "product_id": 2000,
                "event_type": "purchase", "price": 10.0, "ts": 12}),                        # ts_fora_da_faixa
    json.dumps({"event_id": "evt-sujo-07", "user_id": 1001, "product_id": 999999,
                "event_type": "purchase", "price": 10.0, "ts": 1704067200}),                # produto_inexistente
]

#: Prefixo do raw (no bucket e no disco) para cada arquivo do gerador.
PREFIXO_RAW = {
    "events.jsonl": "events",
    "events.parquet": "events_parquet",
    "products.json": "products",
    "products.parquet": "products_parquet",
    "reviews.jsonl": "reviews",
    "features.parquet": "features",
    "titles.txt": "titles",
}

REVIEWS_SUJAS = [
    json.dumps({"review_id": "rev-sujo-01", "product_id": 2000, "rating": 9, "text": "x"}),  # rating_fora_da_faixa
]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--origem", type=Path, required=True)
    p.add_argument("--destino", type=Path, required=True)
    a = p.parse_args()

    if a.destino.exists():
        shutil.rmtree(a.destino)
    for arquivo in sorted(a.origem.iterdir()):
        if arquivo.name in PREFIXO_RAW:
            pasta = a.destino / PREFIXO_RAW[arquivo.name]
            pasta.mkdir(parents=True, exist_ok=True)
            shutil.copy2(arquivo, pasta / arquivo.name)

    eventos = a.destino / "events" / "events.jsonl"
    primeira = eventos.read_text(encoding="utf-8").splitlines()[0]
    with eventos.open("a", encoding="utf-8") as fh:
        for linha in EVENTOS_SUJOS + [primeira]:   # a cópia da 1ª linha -> event_id_duplicado
            fh.write(linha + "\n")

    produtos = a.destino / "products" / "products.json"
    catalogo = json.loads(produtos.read_text(encoding="utf-8"))
    catalogo.append({"product_id": 999998, "category": "casa", "brand": "acme",
                     "price": 0, "title": "produto sem preco"})                              # preco_invalido
    produtos.write_text(json.dumps(catalogo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with (a.destino / "reviews" / "reviews.jsonl").open("a", encoding="utf-8") as fh:
        for linha in REVIEWS_SUJAS:
            fh.write(linha + "\n")

    print(f"raw sujo criado em {a.destino}: +{len(EVENTOS_SUJOS) + 1} eventos, +1 produto, "
          f"+{len(REVIEWS_SUJAS)} review inválidos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
