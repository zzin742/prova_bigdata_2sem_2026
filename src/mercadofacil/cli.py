"""Ponto de entrada da Interface de Execução (``./run.sh``).

Uso::

    ./run.sh <estagio> --input <entrada> --output <saida>
    ./run.sh api --input <diretorio> [--port <porta>]

Código de saída 0 em sucesso; diferente de 0 em estágio desconhecido,
entrada inexistente ou falha de execução.
"""
from __future__ import annotations

import argparse
import importlib
import logging
import sys
from pathlib import Path
from typing import Callable, Sequence

ESTAGIOS: tuple[str, ...] = (
    "wordcount",
    "stream",
    "nosql",
    "rdd",
    "sql",
    "ml",
    "nlp",
    "dw",
    "viz",
    "pipeline",
    "api",
)

#: Estágios cuja entrada é um diretório (os demais recebem um arquivo).
ENTRADA_DIRETORIO = {"sql", "pipeline", "api"}

EXIT_OK = 0
EXIT_FALHA = 1
EXIT_USO = 2

_LOG = logging.getLogger("mercadofacil")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run.sh",
        description="Estágios do pipeline de dados da MercadoFacil.",
    )
    p.add_argument("estagio", help=f"um de: {', '.join(ESTAGIOS)}")
    p.add_argument("--input", required=True, help="arquivo ou diretório de entrada")
    p.add_argument("--output", help="arquivo de saída (todos exceto api)")
    p.add_argument("--port", type=int, default=8000, help="porta da API (padrão 8000)")
    return p


def _carregar(estagio: str) -> Callable[..., object]:
    modulo = importlib.import_module(f"mercadofacil.stages.{estagio}")
    return getattr(modulo, "executar")


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse encerra com 2 em erro de uso
        return EXIT_USO if exc.code else EXIT_OK

    if args.estagio not in ESTAGIOS:
        _LOG.error("estágio desconhecido: %s (válidos: %s)", args.estagio, ", ".join(ESTAGIOS))
        return EXIT_USO

    entrada = Path(args.input)
    if args.estagio in ENTRADA_DIRETORIO:
        if not entrada.is_dir():
            _LOG.error("entrada precisa ser um diretório existente: %s", entrada)
            return EXIT_FALHA
    elif not entrada.is_file():
        _LOG.error("arquivo de entrada inexistente: %s", entrada)
        return EXIT_FALHA

    if args.estagio != "api" and not args.output:
        _LOG.error("o estágio %s exige --output", args.estagio)
        return EXIT_USO

    try:
        executar = _carregar(args.estagio)
        if args.estagio == "api":
            executar(entrada, porta=args.port)
        else:
            saida = Path(args.output)
            if saida.is_dir():
                _LOG.error("--output deve ser um arquivo, não um diretório: %s", saida)
                return EXIT_FALHA
            executar(entrada, saida)
            _LOG.info("estágio %s concluído: %s", args.estagio, saida)
    except KeyboardInterrupt:
        return EXIT_OK
    except Exception:  # noqa: BLE001 - qualquer falha vira código != 0
        _LOG.exception("falha ao executar o estágio %s", args.estagio)
        return EXIT_FALHA
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
