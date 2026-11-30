"""Importação experimental para um banco informado explicitamente."""

import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from villaz_knowledge.chatgpt_importer import import_conversations
from villaz_knowledge.storage import open_database


def peak_rss_bytes() -> int | None:
    """Pico RSS do processo nas plataformas com unidade conhecida."""
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (ImportError, OSError, ValueError):
        return None
    if sys.platform.startswith("linux"):
        return peak * 1024
    if sys.platform == "darwin":
        return peak
    return None


def run_import(database: str | Path, files: list[str | Path], *, reimport: bool = False) -> dict:
    """Importa para banco novo ou existente explicitamente autorizado."""
    path = Path(database).expanduser()
    if str(path) == ":memory:":
        raise ValueError("Destino persistente obrigatório")
    # Não permitir que o destino seja uma entrada, inclusive por link simbólico
    # ou hard link. O teste antecede qualquer abertura do banco.
    for source in files:
        input_path = Path(source).expanduser()
        if path.resolve() == input_path.resolve() or (
            path.exists() and input_path.exists() and os.path.samefile(path, input_path)
        ):
            raise ValueError("Entrada e destino coincidem")
    if reimport:
        if not path.is_file():
            raise ValueError("Reimportação requer um banco existente")
    else:
        # O_EXCL impede substituir um arquivo existente mesmo em caso de corrida.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    with closing(open_database(path)) as connection:
        imported = import_conversations(connection, files)
        integrity = connection.execute("PRAGMA integrity_check").fetchall()
        foreign_errors = sum(1 for _ in connection.execute("PRAGMA foreign_key_check"))
        return {
            "importacao": asdict(imported),
            "conversas_no_banco": connection.execute("SELECT count(*) FROM conversations").fetchone()[0],
            "nos_no_banco": connection.execute("SELECT count(*) FROM message_nodes").fetchone()[0],
            "mensagens_indexadas": connection.execute("SELECT count(*) FROM message_search").fetchone()[0],
            "integridade_ok": integrity == [("ok",)],
            "erros_chaves_estrangeiras": foreign_errors,
            "pico_rss_bytes": peak_rss_bytes(),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Importa JSON para SQLite experimental.")
    parser.add_argument("--database", required=True, metavar="BANCO")
    parser.add_argument("--reimport", action="store_true", help="Autoriza usar um banco existente.")
    parser.add_argument("arquivos", nargs="+", metavar="ARQUIVO_JSON")
    args = parser.parse_args(argv)
    try:
        result = run_import(args.database, args.arquivos, reimport=args.reimport)
    except (OSError, ValueError, sqlite3.Error):
        # Erros de SO e SQLite podem conter caminhos ou dados; não os exibir.
        print(json.dumps({"erro": "Falha ao abrir banco ou executar importação."}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    imported = result["importacao"]
    return int(bool(imported["conflicts"] or imported["validation_errors"] or imported["file_errors"]
                    or not result["integridade_ok"] or result["erros_chaves_estrangeiras"]))


if __name__ == "__main__":
    raise SystemExit(main())
