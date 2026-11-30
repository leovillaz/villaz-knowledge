"""Serviços transacionais de projetos e documentos, independentes da interface."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

_UNSET = object()


class RevisionConflict(ValueError):
    """A revisão esperada já não é a revisão atual."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _required(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} obrigatório.")
    return value


def _foreign_keys(connection):
    if not connection.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise ValueError("Chaves estrangeiras devem estar habilitadas.")


@contextmanager
def _atomic(connection):
    _foreign_keys(connection)
    connection.execute("SAVEPOINT knowledge_operation")
    try:
        yield
        connection.execute("RELEASE SAVEPOINT knowledge_operation")
    except Exception:
        connection.execute("ROLLBACK TO SAVEPOINT knowledge_operation")
        connection.execute("RELEASE SAVEPOINT knowledge_operation")
        raise


def _get(connection, sql, values):
    cursor = connection.execute(sql, values)
    row = cursor.fetchone()
    if row is None:
        raise LookupError("Registro não encontrado.")
    return dict(zip((column[0] for column in cursor.description), row))


def create_project(connection, name, description=None):
    _required(name, "Nome")
    if description is not None and not isinstance(description, str):
        raise ValueError("Descrição inválida.")
    identifier, now = str(uuid4()), _now()
    with _atomic(connection):
        connection.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?, 'active')", (identifier, name, description, now, now))
    return get_project(connection, identifier)


def get_project(connection, identifier):
    return _get(connection, "SELECT * FROM projects WHERE id = ?", (identifier,))


def list_projects(connection):
    cursor = connection.execute("SELECT * FROM projects ORDER BY name, id")
    names = [col[0] for col in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def update_project(connection, identifier, *, name, description=None, status=None):
    _required(name, "Nome")
    if status not in (None, "active", "archived") or (description is not None and not isinstance(description, str)):
        raise ValueError("Projeto inválido.")
    with _atomic(connection):
        current = get_project(connection, identifier)
        status = current["status"] if status is None else status
        if (name, description, status) != (current["name"], current["description"], current["status"]):
            connection.execute("UPDATE projects SET name=?, description=?, status=?, updated_at=? WHERE id=?",
                               (name, description, status, _now(), identifier))
    return get_project(connection, identifier)


def set_project_status(connection, identifier, status):
    with _atomic(connection):
        current = get_project(connection, identifier)
        return update_project(connection, identifier, name=current["name"], description=current["description"], status=status)


def create_document(connection, title, content, project_id=None):
    _required(title, "Título")
    if not isinstance(content, str):
        raise ValueError("Conteúdo Markdown inválido.")
    identifier, now = str(uuid4()), _now()
    with _atomic(connection):
        connection.execute("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, 'active', 1)",
                           (identifier, title, content, project_id, now, now))
        connection.execute("INSERT INTO document_revisions VALUES (?, 1, ?, ?, ?, 'active', ?)",
                           (identifier, title, content, project_id, now))
    return get_document(connection, identifier)


def get_document(connection, identifier):
    return _get(connection, "SELECT * FROM documents WHERE id = ?", (identifier,))


def list_documents(connection):
    cursor = connection.execute("SELECT * FROM documents ORDER BY title, id")
    names = [col[0] for col in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def document_history(connection, identifier):
    get_document(connection, identifier)
    cursor = connection.execute("SELECT * FROM document_revisions WHERE document_id = ? ORDER BY revision", (identifier,))
    names = [col[0] for col in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def update_document(connection, identifier, expected_revision, *, title, content, project_id=_UNSET, status=None):
    _required(title, "Título")
    if not isinstance(content, str) or status not in (None, "active", "trashed"):
        raise ValueError("Documento inválido.")
    if type(expected_revision) is not int or expected_revision < 1:
        raise ValueError("Revisão esperada inválida.")
    with _atomic(connection):
        current = get_document(connection, identifier)
        if current["revision"] != expected_revision:
            raise RevisionConflict("Revisão divergente.")
        project_id = current["project_id"] if project_id is _UNSET else project_id
        status = current["status"] if status is None else status
        values = (title, content, project_id, status)
        if values != tuple(current[key] for key in ("title", "content", "project_id", "status")):
            now, revision = _now(), expected_revision + 1
            result = connection.execute("UPDATE documents SET title=?, content=?, project_id=?, status=?, updated_at=?, revision=? WHERE id=? AND revision=?",
                                        (*values, now, revision, identifier, expected_revision))
            if result.rowcount != 1:
                raise RevisionConflict("Revisão divergente.")
            connection.execute("INSERT INTO document_revisions VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (identifier, revision, *values, now))
    return get_document(connection, identifier)


def set_document_status(connection, identifier, expected_revision, status):
    with _atomic(connection):
        current = get_document(connection, identifier)
        return update_document(connection, identifier, expected_revision, title=current["title"], content=current["content"],
                               project_id=current["project_id"], status=status)


def restore_revision(connection, identifier, expected_revision, revision):
    with _atomic(connection):
        old = _get(connection, "SELECT * FROM document_revisions WHERE document_id=? AND revision=?", (identifier, revision))
        return update_document(connection, identifier, expected_revision, title=old["title"], content=old["content"],
                               project_id=old["project_id"], status=old["status"])
