"""Estágio ``api``: serviço HTTP somente-leitura sobre as saídas do pipeline.

Implementado com ``http.server.ThreadingHTTPServer`` da biblioteca padrão:
um processo próprio que atende cada conexão numa thread, sem dependências
extras (o container roda sem rede, e ``requirements.txt`` não traz framework
web). Os quatro arquivos são lidos e validados **uma vez** na inicialização;
as requisições só leem estruturas imutáveis em memória (sem locks, sem
escrita em disco).
"""
from __future__ import annotations

import json
import logging
import signal
import sys
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from mercadofacil.io_utils import exigir_diretorio, read_csv_dicts

_LOG = logging.getLogger(__name__)

PORTA_PADRAO = 8000
HOST_PADRAO = "0.0.0.0"
ARQUIVOS_API = (
    "revenue_by_category.csv",
    "top_categories.csv",
    "dashboard_dataset.csv",
    "pipeline_summary.json",
)


@dataclass(frozen=True)
class DadosApi:
    """Dados carregados na inicialização (somente leitura)."""

    receita_por_categoria: tuple[dict[str, str], ...]
    indice_receita: dict[str, dict[str, str]]
    top_categorias: tuple[dict[str, Any], ...]
    resumo: dict[str, Any]


def carregar_dados(diretorio: Path) -> DadosApi:
    """Lê e valida os arquivos de entrada da API."""
    diretorio = exigir_diretorio(diretorio)
    faltando = [a for a in ARQUIVOS_API if not (diretorio / a).is_file()]
    if faltando:
        raise FileNotFoundError(f"arquivos ausentes em {diretorio}: {faltando}")

    receita = sorted(
        (
            {"category": l["category"], "revenue": f"{float(l['revenue']):.2f}"}
            for l in read_csv_dicts(diretorio / "revenue_by_category.csv")
        ),
        key=lambda d: d["category"],
    )
    top = sorted(
        (
            {
                "category": l["category"],
                "pct_share": f"{float(l['pct_share']):.2f}",
                "rank": int(l["rank"]),
                "revenue": f"{float(l['revenue']):.2f}",
            }
            for l in read_csv_dicts(diretorio / "dashboard_dataset.csv")
        ),
        key=lambda d: d["rank"],
    )
    # top_categories.csv é validado (precisa existir e ser legível), embora a
    # rota /top-categorias sirva o dashboard_dataset.csv, que o contém.
    read_csv_dicts(diretorio / "top_categories.csv")
    resumo = json.loads((diretorio / "pipeline_summary.json").read_text(encoding="utf-8"))
    return DadosApi(
        receita_por_categoria=tuple(receita),
        indice_receita={d["category"]: d for d in receita},
        top_categorias=tuple(top),
        resumo=resumo,
    )


def _resolver(dados: DadosApi, caminho: str) -> tuple[HTTPStatus, Any] | None:
    """Roteia um caminho GET. ``None`` significa rota inexistente."""
    if caminho == "/health":
        return HTTPStatus.OK, {"status": "ok"}
    if caminho == "/receita-por-categoria":
        return HTTPStatus.OK, list(dados.receita_por_categoria)
    prefixo = "/receita-por-categoria/"
    if caminho.startswith(prefixo) and len(caminho) > len(prefixo):
        categoria = unquote(caminho[len(prefixo):])
        if "/" in categoria:
            return None
        item = dados.indice_receita.get(categoria)
        if item is None:
            return HTTPStatus.NOT_FOUND, {"erro": f"categoria não encontrada: {categoria}"}
        return HTTPStatus.OK, item
    if caminho == "/top-categorias":
        return HTTPStatus.OK, list(dados.top_categorias)
    if caminho == "/resumo":
        return HTTPStatus.OK, dados.resumo
    return None


def criar_handler(dados: DadosApi) -> type[BaseHTTPRequestHandler]:
    """Cria a classe de handler ligada aos dados carregados."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "MercadoFacilAPI/1.0"
        protocol_version = "HTTP/1.1"

        def _enviar(self, status: HTTPStatus, corpo: Any, extra: dict[str, str] | None = None,
                    com_corpo: bool = True) -> None:
            dados_json = json.dumps(corpo, ensure_ascii=False, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(dados_json)))
            for chave, valor in (extra or {}).items():
                self.send_header(chave, valor)
            self.end_headers()
            if com_corpo:
                self.wfile.write(dados_json)

        def _caminho(self) -> str:
            caminho = urlsplit(self.path).path
            return caminho.rstrip("/") if len(caminho) > 1 else caminho

        def do_GET(self) -> None:  # noqa: N802 (nome exigido pela stdlib)
            resposta = _resolver(dados, self._caminho())
            if resposta is None:
                self._enviar(HTTPStatus.NOT_FOUND, {"erro": f"caminho inexistente: {self._caminho()}"})
            else:
                self._enviar(*resposta)

        def do_HEAD(self) -> None:  # noqa: N802
            resposta = _resolver(dados, self._caminho())
            if resposta is None:
                self._enviar(HTTPStatus.NOT_FOUND, {"erro": "caminho inexistente"}, com_corpo=False)
            else:
                self._enviar(*resposta, com_corpo=False)

        def _metodo_nao_permitido(self) -> None:
            # Descarta o corpo da requisição para manter a conexão consistente.
            tamanho = int(self.headers.get("Content-Length") or 0)
            if tamanho:
                self.rfile.read(tamanho)
            if _resolver(dados, self._caminho()) is None:
                self._enviar(HTTPStatus.NOT_FOUND, {"erro": f"caminho inexistente: {self._caminho()}"})
            else:
                self._enviar(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    {"erro": f"método não permitido: {self.command}"},
                    extra={"Allow": "GET, HEAD"},
                )

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _metodo_nao_permitido

        def log_message(self, formato: str, *args: Any) -> None:
            _LOG.info("%s - %s", self.address_string(), formato % args)

    return Handler


def criar_servidor(diretorio: Path, porta: int = PORTA_PADRAO, host: str = HOST_PADRAO) -> ThreadingHTTPServer:
    """Carrega os dados e cria o servidor (sem iniciá-lo)."""
    dados = carregar_dados(diretorio)
    servidor = ThreadingHTTPServer((host, porta), criar_handler(dados))
    servidor.daemon_threads = True
    return servidor


def executar(entrada: Path, porta: int = PORTA_PADRAO, host: str = HOST_PADRAO) -> None:
    """Sobe a API em primeiro plano até receber SIGINT/SIGTERM."""
    servidor = criar_servidor(entrada, porta, host)

    def _encerrar(signum: int, _frame: Any) -> None:
        _LOG.info("api: sinal %s recebido, encerrando", signum)
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _encerrar)
    print(f"[api] servindo em http://{host}:{porta} (dados: {entrada})", file=sys.stderr, flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()
