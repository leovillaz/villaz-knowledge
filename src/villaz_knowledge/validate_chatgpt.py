"""Pré-validação agregada de arquivos de conversas, sem acesso a banco."""

import argparse
import json
import tracemalloc
from collections import Counter
from pathlib import Path
from typing import Iterable

from villaz_knowledge.chatgpt_importer import _project, load_conversations


ERROR_CATEGORIES = {
    "Conversa deve ser um objeto": "conversa",
    "Registro JSON incompatível": "registro_json",
    "Identificadores de conversa inválidos": "id_conversa",
    "Mapping deve ser um objeto": "mapping",
    "Título inválido": "campos_conversa",
    "Timestamp inválido": "campos_conversa",
    "Nó inválido": "no",
    "Identificador de nó inconsistente": "id_no",
    "Lista de filhos inválida": "ramificacoes",
    "Referência de filho inválida": "ramificacoes",
    "Referência de pai inválida": "ramificacoes",
    "Referências de pai e filho inconsistentes": "ramificacoes",
    "Ciclo entre nós": "ramificacoes",
    "Nó atual inválido": "current_node",
    "Mensagem inválida": "mensagem",
    "Autor inválido": "mensagem",
    "Conteúdo inválido": "mensagem",
    "Papel inválido": "mensagem",
    "Tipo de conteúdo inválido": "mensagem",
    "Partes de conteúdo inválidas": "mensagem",
}


def validate_files(paths: Iterable[str | Path]) -> dict:
    """Conta nós e mensagens reconhecíveis, inclusive em conversas inválidas."""
    result = {"total_conversas": 0, "conversas_compativeis": 0,
              "conversas_incompativeis": 0, "total_nos": 0,
              "total_mensagens": 0, "arquivos_invalidos": 0}
    errors = Counter()
    for path in paths:
        try:
            records = load_conversations(path)
        except (OSError, UnicodeError, ValueError, RecursionError):
            result["arquivos_invalidos"] += 1
            errors["arquivo_invalido"] += 1
            continue
        for raw in records:
            result["total_conversas"] += 1
            mapping = raw.get("mapping") if isinstance(raw, dict) else None
            if isinstance(mapping, dict):
                result["total_nos"] += len(mapping)
                result["total_mensagens"] += sum(
                    1 for node in mapping.values()
                    if isinstance(node, dict) and node.get("message") is not None
                )
            try:
                _project(raw)
            except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
                result["conversas_incompativeis"] += 1
                # Apenas mensagens conhecidas e constantes podem virar categorias.
                errors[ERROR_CATEGORIES.get(str(exc), "outro_erro_validacao")] += 1
            else:
                result["conversas_compativeis"] += 1
        del records
    result["categorias_erros"] = dict(sorted(errors.items()))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pré-valida JSON sem importar ou mostrar dados pessoais.")
    parser.add_argument("arquivos", nargs="+", metavar="ARQUIVO_JSON")
    args = parser.parse_args(argv)
    tracemalloc.start()
    try:
        report = validate_files(args.arquivos)
        report["pico_memoria_python_bytes"] = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["arquivos_invalidos"] or report["conversas_incompativeis"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
