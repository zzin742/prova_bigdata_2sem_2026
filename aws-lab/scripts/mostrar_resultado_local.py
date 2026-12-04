"""Imprime as tabelas gold e a quarentena geradas pelo job local."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

pd.set_option("display.width", 160)
pd.set_option("display.max_columns", 20)


def main(base: Path) -> int:
    for tabela in sorted((base / "gold").iterdir()):
        print(f"\n=== gold/{tabela.name} ===")
        print(pd.read_parquet(tabela).head(15).to_string(index=False))
    q = pd.read_parquet(base / "quarentena")
    print("\n=== quarentena (contagem por entidade e motivo) ===")
    print(q.groupby(["entidade", "motivo"], observed=True).size().to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
