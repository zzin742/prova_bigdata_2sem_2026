"""Testes da API: contrato, erros, concorrência e o processo real via run.sh."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from conftest import RAIZ
from mercadofacil.stages import api

ARQUIVOS = {
    "revenue_by_category.csv": "category,revenue\neletronicos,679.58\nlivros,885.52\nmoda,251.16\n",
    "top_categories.csv": "category,revenue,rank\nlivros,885.52,1\neletronicos,679.58,2\nmoda,251.16,3\n",
    "dashboard_dataset.csv": (
        "category,revenue,rank,pct_share\nlivros,885.52,1,48.76\n"
        "eletronicos,679.58,2,37.42\nmoda,251.16,3,13.83\n"
    ),
    "pipeline_summary.json": json.dumps({"top_category": "livros", "usuarios_com_receita": 6}),
}


@pytest.fixture(scope="module")
def dados_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("api")
    for nome, conteudo in ARQUIVOS.items():
        (d / nome).write_text(conteudo, encoding="utf-8")
    return d


@pytest.fixture(scope="module")
def base_url(dados_dir):
    servidor = api.criar_servidor(dados_dir, porta=0, host="127.0.0.1")
    t = threading.Thread(target=servidor.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}"
    servidor.shutdown()
    servidor.server_close()


def _req(url: str, metodo: str = "GET") -> tuple[int, dict | list, str]:
    req = urllib.request.Request(url, method=metodo, data=b"{}" if metodo in ("POST", "PUT") else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8")), r.headers["Content-Type"]
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8")), e.headers["Content-Type"]


def test_health(base_url) -> None:
    assert _req(base_url + "/health")[:2] == (200, {"status": "ok"})


def test_receita_por_categoria(base_url) -> None:
    status, corpo, tipo = _req(base_url + "/receita-por-categoria")
    assert status == 200 and tipo.startswith("application/json")
    assert corpo == [
        {"category": "eletronicos", "revenue": "679.58"},
        {"category": "livros", "revenue": "885.52"},
        {"category": "moda", "revenue": "251.16"},
    ]


def test_receita_de_uma_categoria(base_url) -> None:
    assert _req(base_url + "/receita-por-categoria/livros")[:2] == (
        200, {"category": "livros", "revenue": "885.52"})
    status, corpo, _ = _req(base_url + "/receita-por-categoria/inexistente")
    assert status == 404 and "erro" in corpo


def test_top_categorias(base_url) -> None:
    status, corpo, _ = _req(base_url + "/top-categorias")
    assert status == 200
    assert [c["rank"] for c in corpo] == [1, 2, 3]
    assert corpo[0] == {"category": "livros", "pct_share": "48.76", "rank": 1, "revenue": "885.52"}


def test_resumo(base_url) -> None:
    assert _req(base_url + "/resumo")[:2] == (200, json.loads(ARQUIVOS["pipeline_summary.json"]))


def test_chaves_ordenadas_no_corpo(base_url) -> None:
    with urllib.request.urlopen(base_url + "/top-categorias") as r:
        bruto = r.read().decode("utf-8")
    assert bruto.index('"category"') < bruto.index('"pct_share"') < bruto.index('"rank"') < bruto.index('"revenue"')


@pytest.mark.parametrize("caminho", ["/", "/nada", "/receita-por-categoria/a/b", "/health/extra"])
def test_caminho_inexistente_404(base_url, caminho) -> None:
    status, corpo, _ = _req(base_url + caminho)
    assert status == 404 and "erro" in corpo


@pytest.mark.parametrize("metodo", ["POST", "PUT", "DELETE", "PATCH"])
def test_metodo_nao_permitido_405(base_url, metodo) -> None:
    status, corpo, _ = _req(base_url + "/health", metodo)
    assert status == 405 and "erro" in corpo


def test_requisicoes_concorrentes(base_url) -> None:
    rotas = ["/health", "/receita-por-categoria", "/top-categorias", "/resumo"] * 50
    with ThreadPoolExecutor(max_workers=32) as pool:
        resultados = list(pool.map(lambda p: _req(base_url + p)[0], rotas))
    assert resultados == [200] * len(rotas)


def test_inicializacao_falha_sem_arquivos(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        api.carregar_dados(tmp_path)


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_processo_real_via_run_sh(dados_dir) -> None:
    """Sobe ``./run.sh api`` como processo próprio e espera /health em até 30 s."""
    porta = _porta_livre()
    env = dict(os.environ, PYTHON=os.environ.get("PYTHON", sys.executable))
    proc = subprocess.Popen(
        [str(RAIZ / "run.sh"), "api", "--input", str(dados_dir), "--port", str(porta)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        limite = time.time() + 30
        while time.time() < limite:
            try:
                assert _req(f"http://127.0.0.1:{porta}/health")[:2] == (200, {"status": "ok"})
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.2)
        else:
            pytest.fail("API não respondeu /health em 30 s")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
