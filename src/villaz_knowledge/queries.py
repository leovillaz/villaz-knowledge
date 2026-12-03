"""Consultas locais de leitura para pesquisa e navegação."""

import sqlite3
import unicodedata
from pathlib import Path

from villaz_knowledge.database import SCHEMA_VERSION


class InvalidSearch(ValueError):
    """Consulta FTS inválida."""


def open_readonly(path: str | Path) -> sqlite3.Connection:
    """Abre arquivo existente sem criar ou inicializar o banco."""
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("O banco deve ser um arquivo existente.")
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("Versão de esquema incompatível.")
        connection.row_factory = sqlite3.Row
        return connection
    except Exception:
        connection.close()
        raise


def _message_matches(connection, sql, parameters):
    try:
        return connection.execute(sql, parameters)
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode != sqlite3.SQLITE_ERROR:
            raise
        raise InvalidSearch("Consulta de pesquisa inválida.") from exc


MESSAGE_MATCHES = """
    FROM message_search AS s
    JOIN conversations AS c ON c.id = s.conversation_id
    WHERE message_search MATCH ?
"""


def search_messages(connection, query, limit=50, *, offset=0):
    """Pesquisa FTS5 parametrizada por mensagem, em ordem determinística."""
    if not query.strip():
        return []
    if not 1 <= limit <= 100:
        raise ValueError("Limite inválido.")
    return _message_matches(connection, """
        SELECT c.id AS conversation_id, c.title, s.node_id,
               snippet(message_search, 2, '', '', '…', 24) AS excerpt
    """ + MESSAGE_MATCHES + "ORDER BY rank, c.id, s.node_id LIMIT ? OFFSET ?",
        (query, limit, offset)).fetchall()


def message_match_count(connection, query):
    if not query.strip():
        return 0
    return _message_matches(connection, "SELECT count(*) " + MESSAGE_MATCHES, (query,)).fetchone()[0]


def _title_key(value):
    if value is None:
        return ""
    return "".join(character for character in unicodedata.normalize("NFD", value.casefold())
                   if unicodedata.category(character) != "Mn")


def conversation_catalog(connection, *, query, mode, offset, limit, exclude_page, exclude_project):
    """Retorna uma linha por conversa e aplica exclusões antes da paginação."""
    clauses, parameters = [], []
    execute = connection.execute
    if query and mode == "title":
        connection.create_function("title_key", 1, _title_key, deterministic=True)
        clauses.append("instr(title_key(c.title), ?) > 0")
        parameters.append(_title_key(query))
    elif query:
        clauses.append("c.id IN (SELECT conversation_id FROM message_search WHERE message_search MATCH ?)")
        parameters.append(query)

        def execute(sql, values):
            return _message_matches(connection, sql, values)

    if exclude_page is not None:
        clauses.append("""NOT EXISTS (SELECT 1 FROM page_conversations pc
                         WHERE pc.page_id=? AND pc.conversation_id=c.id)""")
        parameters.append(exclude_page)
    if exclude_project is not None:
        clauses.append("""NOT EXISTS (SELECT 1 FROM conversation_projects cp
                         WHERE cp.project_id=? AND cp.conversation_id=c.id)""")
        parameters.append(exclude_project)

    source = " FROM conversations c"
    if clauses:
        source += " WHERE " + " AND ".join(clauses)
    total = execute("SELECT count(*)" + source, parameters).fetchone()[0]
    rows = execute("SELECT c.id, c.title, c.created_at, c.updated_at" + source
                   + " ORDER BY c.updated_at DESC, c.id LIMIT ? OFFSET ?",
                   (*parameters, limit, offset)).fetchall()
    return total, rows


def conversation_projects(connection: sqlite3.Connection, conversation_id: str) -> list[sqlite3.Row]:
    """Lista projetos associados sem carregar mensagens da conversa."""
    return connection.execute("""
        SELECT p.id, p.name, p.status, cp.created_at AS linked_at
        FROM conversation_projects AS cp
        JOIN projects AS p ON p.id = cp.project_id
        WHERE cp.conversation_id = ? ORDER BY p.name, p.id
    """, (conversation_id,)).fetchall()


def conversation_paths(connection: sqlite3.Connection, conversation_id: str) -> tuple[str, list[list[sqlite3.Row]], int]:
    """Retorna caminhos raiz-folha e índice da ramificação atual."""
    conversation = connection.execute(
        "SELECT title, current_node_id FROM conversations WHERE id = ?", (conversation_id,)
    ).fetchone()
    if conversation is None:
        raise LookupError("Conversa não encontrada.")
    rows = connection.execute(
        "SELECT node_id, parent_node_id, child_order, role, content_type, text_content "
        "FROM message_nodes WHERE conversation_id = ? ORDER BY child_order, node_id", (conversation_id,)
    ).fetchall()
    children = {}
    nodes = {row["node_id"]: row for row in rows}
    for row in rows:
        parent = row["parent_node_id"]
        if parent is not None and parent not in nodes:
            raise ValueError("Estrutura de conversa inválida.")
        children.setdefault(parent, []).append(row)
    paths = []
    current_path = None
    current = conversation["current_node_id"]
    visited = set()
    stack = [(node, []) for node in reversed(children.get(None, []))]
    while stack:
        node, prefix = stack.pop()
        identifier = node["node_id"]
        if identifier in visited:
            raise ValueError("Estrutura de conversa inválida.")
        visited.add(identifier)
        path = prefix + [node]
        if identifier == current:
            current_path = path
        descendants = children.get(identifier, [])
        if descendants:
            stack.extend((child, path) for child in reversed(descendants))
        else:
            paths.append(path)
    if len(visited) != len(rows):
        raise ValueError("Estrutura de conversa inválida.")
    if current is not None and current not in nodes:
        raise ValueError("Estrutura de conversa inválida.")
    if current_path is not None and children.get(current):
        paths.insert(0, current_path)
    current_index = next((i for i, path in enumerate(paths)
                          if path[-1]["node_id"] == current), 0)
    return conversation["title"], paths, current_index


def search_pages(connection: sqlite3.Connection, workspace: str, query: str, limit: int = 50) -> list[sqlite3.Row]:
    """Pesquisa páginas ativas em um workspace, sem registrar a consulta."""
    if not query.strip():
        return []
    if not 1 <= limit <= 100:
        raise ValueError('Limite inválido.')
    try:
        return connection.execute('''SELECT d.id, d.title,
            snippet(pages_search, 3, '', '', '…', 24) AS excerpt
            FROM pages_search JOIN documents d ON d.id=pages_search.document_id
            JOIN pages p ON p.document_id=d.id
            WHERE pages_search MATCH ? AND p.workspace_id=? AND d.status='active'
            ORDER BY rank, d.id LIMIT ?''', (query, workspace, limit)).fetchall()
    except sqlite3.OperationalError as exc:
        raise InvalidSearch('Consulta de pesquisa inválida.') from exc
