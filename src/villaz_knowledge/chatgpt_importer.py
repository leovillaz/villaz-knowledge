"""Importação de listas JSON de conversas, sem registrar conteúdo em logs."""

import json
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from villaz_knowledge.storage import save_conversation


@dataclass
class ImportReport:
    imported: int = 0
    skipped: int = 0
    conflicts: int = 0
    validation_errors: int = 0
    file_errors: int = 0


def _invalid_constant(_value: str) -> None:
    raise ValueError("Número JSON inválido")


def _finite_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Número JSON fora do intervalo")
    return result


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Chave JSON duplicada")
        result[key] = value
    return result


def load_conversations(path: str | Path) -> list:
    """Lê um arquivo JSON de conversas usando as regras do importador."""
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("Extensão de arquivo inválida")
    with path.open(encoding="utf-8") as stream:
        records = json.load(stream, parse_constant=_invalid_constant,
                            parse_float=_finite_float, object_pairs_hook=_unique_object)
    if not isinstance(records, list):
        raise ValueError("Arquivo deve conter uma lista")
    return records


def _project(raw: object) -> tuple[dict, list[dict]]:
    if not isinstance(raw, dict):
        raise ValueError("Conversa deve ser um objeto")
    try:
        json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError, TypeError, RecursionError) as exc:
        raise ValueError("Registro JSON incompatível") from exc
    ids = [raw.get(key) for key in ("id", "conversation_id") if raw.get(key) is not None]
    if not ids or any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != 1:
        raise ValueError("Identificadores de conversa inválidos")
    mapping = raw.get("mapping")
    if not isinstance(mapping, dict):
        raise ValueError("Mapping deve ser um objeto")
    title = raw.get("title")
    if title is not None and not isinstance(title, str):
        raise ValueError("Título inválido")
    for key in ("create_time", "update_time"):
        value = raw.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError("Timestamp inválido")
        if isinstance(value, int) and not -(2 ** 63) <= value < 2 ** 63:
            raise ValueError("Timestamp inválido")
    orders = {}
    for node_id, node in mapping.items():
        if not isinstance(node_id, str) or not node_id or not isinstance(node, dict):
            raise ValueError("Nó inválido")
        if node.get("id") is not None and node["id"] != node_id:
            raise ValueError("Identificador de nó inconsistente")
        children = node.get("children")
        if not isinstance(children, list):
            raise ValueError("Lista de filhos inválida")
        for index, child in enumerate(children):
            if not isinstance(child, str) or child not in mapping or child in orders:
                raise ValueError("Referência de filho inválida")
            orders[child] = (node_id, index)

    nodes = []
    for node_id, node in mapping.items():
        parent = node.get("parent")
        if parent is not None and (not isinstance(parent, str) or parent not in mapping):
            raise ValueError("Referência de pai inválida")
        if parent is None:
            if node_id in orders:
                raise ValueError("Referências de pai e filho inconsistentes")
            order = None
        else:
            if node_id not in orders or orders[node_id][0] != parent:
                raise ValueError("Referências de pai e filho inconsistentes")
            order = orders[node_id][1]
        message = node.get("message")
        role = content_type = text = None
        if message is not None:
            if not isinstance(message, dict):
                raise ValueError("Mensagem inválida")
            author = message.get("author")
            content = message.get("content")
            if author is not None and not isinstance(author, dict):
                raise ValueError("Autor inválido")
            if content is not None and not isinstance(content, dict):
                raise ValueError("Conteúdo inválido")
            role = (author or {}).get("role")
            content_type = (content or {}).get("content_type")
            if role is not None and not isinstance(role, str):
                raise ValueError("Papel inválido")
            if content_type is not None and not isinstance(content_type, str):
                raise ValueError("Tipo de conteúdo inválido")
            if content_type in ("text", "multimodal_text"):
                parts = (content or {}).get("parts", [])
                if not isinstance(parts, list):
                    raise ValueError("Partes de conteúdo inválidas")
                fragments = [part if isinstance(part, str) else part.get("text")
                             for part in parts if isinstance(part, (str, dict))]
                text = "\n".join(fragment for fragment in fragments if isinstance(fragment, str))
        nodes.append({"node_id": node_id, "parent_node_id": parent, "child_order": order,
                      "role": role, "content_type": content_type, "text_content": text})
    current = raw.get("current_node")
    if current is not None and (not isinstance(current, str) or current not in mapping):
        raise ValueError("Nó atual inválido")
    visited = set()
    for node_id in mapping:
        chain = set()
        current_node = node_id
        while current_node is not None and current_node not in visited:
            if current_node in chain:
                raise ValueError("Ciclo entre nós")
            chain.add(current_node)
            current_node = mapping[current_node].get("parent")
        visited.update(chain)
    return ({"id": ids[0], "title": title or "", "created_at": raw.get("create_time"),
             "updated_at": raw.get("update_time"), "current_node_id": current,
             "raw": raw}, nodes)


def import_conversations(connection: sqlite3.Connection, paths: Iterable[str | Path]) -> ImportReport:
    """Importa um arquivo JSON por vez; erros de arquivo e conversa são contados.

    Uma transação externa, se existir, permanece sob controle do chamador.
    Erros do SQLite são propagados; nenhum conteúdo ou caminho é registrado.
    """
    report = ImportReport()
    for path in paths:
        try:
            records = load_conversations(path)
        except (OSError, UnicodeError, ValueError, RecursionError):
            report.file_errors += 1
            continue
        for raw in records:
            try:
                conversation, nodes = _project(raw)
                connection.execute("SAVEPOINT villaz_import")
                try:
                    existing = connection.execute(
                        "SELECT raw_json FROM conversations WHERE id = ?", (conversation["id"],)
                    ).fetchone()
                    if existing is None:
                        save_conversation(connection, conversation, nodes)
                        result = "imported"
                    else:
                        try:
                            old = json.loads(existing[0]) if existing[0] is not None else None
                            same = (json.dumps(old, sort_keys=True, ensure_ascii=False, allow_nan=False)
                                    == json.dumps(raw, sort_keys=True, ensure_ascii=False, allow_nan=False))
                        except (ValueError, TypeError):
                            same = False
                        result = "skipped" if same else "conflicts"
                    connection.execute("RELEASE SAVEPOINT villaz_import")
                except Exception:
                    connection.execute("ROLLBACK TO SAVEPOINT villaz_import")
                    connection.execute("RELEASE SAVEPOINT villaz_import")
                    raise
            except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                report.validation_errors += 1
                continue
            setattr(report, result, getattr(report, result) + 1)
        del records
    return report
