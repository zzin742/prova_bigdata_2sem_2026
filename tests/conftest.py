"""Fixtures compartilhadas pelos testes."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
AMOSTRA = RAIZ / "data" / "amostra"
sys.path.insert(0, str(RAIZ / "src"))


@pytest.fixture(scope="session")
def amostra() -> Path:
    return AMOSTRA


@pytest.fixture(scope="session")
def spark():
    from mercadofacil.spark_session import obter_spark

    sessao = obter_spark("mf-testes")
    yield sessao
    sessao.stop()


def rodar(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Executa o ``run.sh`` como a correção faz (processo separado)."""
    env = dict(os.environ)
    env.setdefault("PYTHON", sys.executable)
    return subprocess.run(
        [str(RAIZ / "run.sh"), *args],
        cwd=str(cwd or RAIZ),
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
