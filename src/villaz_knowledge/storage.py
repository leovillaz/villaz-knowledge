"""Gerenciamento de conexoes SQLite persistentes."""

import json
import sqlite3
from pathlib import Path

from villaz_knowledge.database import check_schema, initialize_database


def open_database(path: str | Path) -> sqlite3.Connection:
    """Abre ou cria um banco SQLite persistente."""

    db_path = Path(path).expanduser()

    if str(db_path) == ":memory:":
        raise ValueError("Informe um caminho de arquivo persistente.")

    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(db_path))

    try:
        check_schema(connection)
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA journal_mode = WAL")

        initialize_database(connection)

        return connection

    except Exception:
        connection.close()
        raise


def save_conversation(connection: sqlite3.Connection, conversation: dict, nodes: list[dict]) -> None:
    """Grava uma conversa nova e suas projeções após validar toda a árvore.

    ``raw`` contém o registro integral, incluindo os nós originais. As demais
    propriedades são projeções fornecidas pelo chamador, não um importador.
    """
    if not connection.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise ValueError("Chaves estrangeiras devem estar habilitadas.")
    conversation_id = conversation["id"]
    if not isinstance(conversation_id, str) or not conversation_id:
        raise ValueError("ID de conversa inválido.")
    if not isinstance(conversation["raw"], dict):
        raise ValueError("O registro original deve ser um objeto JSON.")
    raw_json = json.dumps(conversation["raw"], ensure_ascii=False, allow_nan=False)
    by_id = {}
    for node in nodes:
        node_id = node["node_id"]
        if not isinstance(node_id, str) or not node_id or node_id in by_id:
            raise ValueError("ID de nó inválido ou duplicado.")
        by_id[node_id] = node

    sibling_orders = {}
    for node_id, node in by_id.items():
        parent = node.get("parent_node_id")
        order = node.get("child_order")
        if parent is not None:
            if not isinstance(parent, str) or parent not in by_id:
                raise ValueError(f"Pai inexistente para {node_id}.")
            if type(order) is not int or order < 0:
                raise ValueError(f"Ordem inválida para {node_id}.")
            sibling_orders.setdefault(parent, []).append(order)
        elif order is not None:
            raise ValueError("Nós raiz não possuem ordem de filho.")
    for orders in sibling_orders.values():
        if sorted(orders) != list(range(len(orders))):
            raise ValueError("Ordens dos filhos devem ser únicas e consecutivas.")

    visited = set()
    for node_id in by_id:
        path = set()
        current = node_id
        while current is not None and current not in visited:
            if current in path:
                raise ValueError("Ciclo entre nós.")
            path.add(current)
            current = by_id[current].get("parent_node_id")
        visited.update(path)
    current = conversation.get("current_node_id")
    if current is not None and current not in by_id:
        raise ValueError("Nó atual inexistente.")

    connection.execute("SAVEPOINT villaz_save_conversation")
    try:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at, current_node_id, raw_json) VALUES (?, ?, ?, ?, ?, ?)",
            (conversation_id, conversation.get("title", ""), conversation.get("created_at"),
             conversation.get("updated_at"), current, raw_json),
        )
        connection.executemany(
            "INSERT INTO message_nodes (conversation_id, node_id, parent_node_id, child_order, role, content_type, text_content) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(conversation_id, node["node_id"], node.get("parent_node_id"), node.get("child_order"),
              node.get("role"), node.get("content_type"), node.get("text_content")) for node in nodes],
        )
        connection.execute("RELEASE SAVEPOINT villaz_save_conversation")
    except Exception:
        connection.execute("ROLLBACK TO SAVEPOINT villaz_save_conversation")
        connection.execute("RELEASE SAVEPOINT villaz_save_conversation")
        raise
