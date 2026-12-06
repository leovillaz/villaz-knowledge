"""Serviços transacionais de projetos e documentos, independentes da interface."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from villaz_knowledge import schema_versions as sv

_UNSET = object()


class RevisionConflict(ValueError):
    """A revisão esperada já não é a revisão atual."""


class ProjectConflict(ValueError):
    """O projeto foi alterado desde que o formulário foi aberto."""


class DuplicateAssociation(ValueError):
    """O vínculo solicitado já existe."""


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


def _reserve_write(connection):
    # Uma escrita sem linhas reserva o escritor antes de ler precondições.
    connection.execute("UPDATE documents SET revision=revision WHERE 0")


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


def link_conversation_project(connection, conversation_id, project_id):
    """Associa uma conversa a um projeto ativo, sem copiar o conteúdo."""
    _required(conversation_id, "Conversa")
    _required(project_id, "Projeto")
    with _atomic(connection):
        _reserve_write(connection)
        project = get_project(connection, project_id)
        if connection.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is None:
            raise LookupError("Conversa não encontrada.")
        if project["status"] == "archived":
            raise ValueError("Projetos arquivados não aceitam novas associações.")
        if connection.execute(
            "SELECT 1 FROM conversation_projects WHERE project_id = ? AND conversation_id = ?",
            (project_id, conversation_id),
        ).fetchone() is not None:
            raise DuplicateAssociation("A conversa já está associada ao projeto.")
        if connection.execute("PRAGMA user_version").fetchone()[0] == sv.FINAL_VERSION:
            connection.execute("""INSERT INTO conversation_projects
                (project_id, conversation_id, created_at, workspace_id)
                VALUES (?, ?, ?, ?)""",
                (project_id, conversation_id, _now(), project["workspace_id"]))
        else:
            connection.execute(
                "INSERT INTO conversation_projects (project_id, conversation_id, created_at) VALUES (?, ?, ?)",
                (project_id, conversation_id, _now()),
            )
        return get_conversation_project(connection, conversation_id, project_id)


def get_conversation_project(connection, conversation_id, project_id):
    return _get(connection, """
        SELECT cp.project_id, cp.conversation_id, cp.created_at,
               p.name AS project_name, p.status AS project_status,
               c.title AS conversation_title
        FROM conversation_projects AS cp
        JOIN projects AS p ON p.id = cp.project_id
        JOIN conversations AS c ON c.id = cp.conversation_id
        WHERE cp.conversation_id = ? AND cp.project_id = ?
    """, (conversation_id, project_id))


def unlink_conversation_project(connection, conversation_id, project_id):
    _required(conversation_id, "Conversa")
    _required(project_id, "Projeto")
    with _atomic(connection):
        result = connection.execute(
            "DELETE FROM conversation_projects WHERE conversation_id = ? AND project_id = ?",
            (conversation_id, project_id),
        )
        if result.rowcount != 1:
            raise LookupError("Associação não encontrada.")
    return True


def list_project_conversations(connection, project_id):
    _required(project_id, "Projeto")
    get_project(connection, project_id)
    cursor = connection.execute("""
        SELECT c.id, c.title, c.created_at, c.updated_at, cp.created_at AS linked_at
        FROM conversation_projects AS cp
        JOIN conversations AS c ON c.id = cp.conversation_id
        WHERE cp.project_id = ? ORDER BY c.title, c.id
    """, (project_id,))
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def list_unlinked_conversations(connection, project_id):
    _required(project_id, "Projeto")
    get_project(connection, project_id)
    cursor = connection.execute("""
        SELECT c.id, c.title, c.created_at, c.updated_at
        FROM conversations AS c
        WHERE NOT EXISTS (
            SELECT 1 FROM conversation_projects AS cp
            WHERE cp.project_id = ? AND cp.conversation_id = c.id
        )
        ORDER BY c.title, c.id
    """, (project_id,))
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def list_conversation_projects(connection, conversation_id):
    _required(conversation_id, "Conversa")
    if connection.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is None:
        raise LookupError("Conversa não encontrada.")
    cursor = connection.execute("""
        SELECT p.id, p.name, p.status, cp.created_at AS linked_at
        FROM conversation_projects AS cp
        JOIN projects AS p ON p.id = cp.project_id
        WHERE cp.conversation_id = ? ORDER BY p.name, p.id
    """, (conversation_id,))
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def conversation_project_count(connection, project_id):
    get_project(connection, project_id)
    return connection.execute(
        "SELECT count(*) FROM conversation_projects WHERE project_id = ?", (project_id,)
    ).fetchone()[0]


def update_project(connection, identifier, *, name, description=None, status=None, expected_updated_at=None):
    _required(name, "Nome")
    if status not in (None, "active", "archived") or (description is not None and not isinstance(description, str)):
        raise ValueError("Projeto inválido.")
    with _atomic(connection):
        _reserve_write(connection)
        current = get_project(connection, identifier)
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ProjectConflict("O projeto foi alterado. Preserve seu texto e abra a edição novamente.")
        status = current["status"] if status is None else status
        if (name, description, status) != (current["name"], current["description"], current["status"]):
            connection.execute("UPDATE projects SET name=?, description=?, status=?, updated_at=? WHERE id=?",
                               (name, description, status, _now(), identifier))
        return get_project(connection, identifier)


def set_project_status(connection, identifier, status):
    if status not in ("active", "archived"):
        raise ValueError("Projeto inválido.")
    with _atomic(connection):
        connection.execute(
            "UPDATE projects SET status=?, updated_at=? WHERE id=? AND status<>?",
            (status, _now(), identifier, status),
        )
        return get_project(connection, identifier)


def create_document(connection, title, content, project_id=None):
    _required(title, "Título")
    if not isinstance(content, str):
        raise ValueError("Conteúdo Markdown inválido.")
    identifier, now = str(uuid4()), _now()
    with _atomic(connection):
        if project_id is not None:
            _reserve_write(connection)
            project = connection.execute('SELECT status FROM projects WHERE id=?', (project_id,)).fetchone()
            if project is not None and project[0] != 'active':
                raise ValueError('Projeto arquivado não aceita novas associações.')
        connection.execute("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, 'active', 1)",
                           (identifier, title, content, project_id, now, now))
        connection.execute("INSERT INTO document_revisions VALUES (?, 1, ?, ?, ?, 'active', ?)",
                           (identifier, title, content, project_id, now))
        workspace = connection.execute('SELECT id FROM workspaces ORDER BY created_at, id LIMIT 1').fetchone()
        if workspace is None:
            raise ValueError('Workspace padrão não encontrado.')
        position = connection.execute('SELECT COALESCE(MAX(position) + 1, 0) FROM pages WHERE workspace_id=? AND parent_id IS NULL',
                                      (workspace[0],)).fetchone()[0]
        connection.execute('INSERT INTO pages VALUES (?, ?, NULL, ?, ?, ?)',
                           (identifier, workspace[0], position, now, now))
        return get_document(connection, identifier)


def _has_generation(connection):
    return connection.execute("""
        SELECT 1 FROM sqlite_master
        WHERE type='table' AND name='document_generations'
    """).fetchone() is not None


def _check_revision(current, expected_revision, expected_generation=None):
    if type(expected_revision) is not int or expected_revision < 1:
        raise ValueError("Revisao esperada invalida.")

    if current["revision"] != expected_revision:
        raise RevisionConflict("Revisao divergente.")

    if "generation" in current:
        if (
            type(expected_generation) is not int
            or expected_generation != current["generation"]
        ):
            raise RevisionConflict("Geracao divergente.")
    elif expected_generation is not None:
        raise RevisionConflict("Geracao indisponivel.")


def get_document(connection, identifier):
    if _has_generation(connection):
        return _get(connection, """
            SELECT d.*, g.generation
            FROM documents d
            JOIN document_generations g ON g.document_id=d.id
            WHERE d.id=?
        """, (identifier,))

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


def update_document(connection, identifier, expected_revision, *, title, content, project_id=_UNSET, status=None, expected_generation=None):
    _required(title, "Título")
    if not isinstance(content, str) or status not in (None, "active", "trashed"):
        raise ValueError("Documento inválido.")
    if type(expected_revision) is not int or expected_revision < 1:
        raise ValueError("Revisão esperada inválida.")
    with _atomic(connection):
        _reserve_write(connection)
        current = get_document(connection, identifier)
        _check_revision(current, expected_revision, expected_generation)
        project_id = current["project_id"] if project_id is _UNSET else project_id
        status = current["status"] if status is None else status
        if project_id is not None and project_id != current['project_id']:
            project = connection.execute('SELECT status FROM projects WHERE id=?', (project_id,)).fetchone()
            if project is not None and project[0] != 'active':
                raise ValueError('Projeto arquivado não aceita novas associações.')
        if current['status'] == 'active' and status == 'trashed':
            if connection.execute("""SELECT 1 FROM pages p JOIN documents d ON d.id=p.document_id
                    WHERE p.parent_id=? AND d.status='active' LIMIT 1""", (identifier,)).fetchone():
                raise ValueError('Página possui filhos ativos.')
        if current['status'] == 'trashed' and status == 'active':
            if connection.execute("""SELECT 1 FROM pages p JOIN documents d ON d.id=p.parent_id
                    WHERE p.document_id=? AND d.status <> 'active'""", (identifier,)).fetchone():
                raise ValueError('Recupere o pai ou escolha outro destino.')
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


def set_document_status(connection, identifier, expected_revision, status, *, expected_generation=None):
    with _atomic(connection):
        _reserve_write(connection)
        current = get_document(connection, identifier)
        return update_document(connection, identifier, expected_revision, title=current["title"], content=current["content"],
                               project_id=current["project_id"], status=status,
                               expected_generation=expected_generation)


def restore_revision(connection, identifier, expected_revision, revision, *,
                     expected_generation=None, expected_target_created_at=None):
    if type(revision) is not int or revision < 1:
        raise ValueError("Revisao de destino invalida.")

    with _atomic(connection):
        _reserve_write(connection)

        current = get_document(connection, identifier)
        _check_revision(current, expected_revision, expected_generation)

        old = _get(connection, """
            SELECT * FROM document_revisions
            WHERE document_id=? AND revision=?
        """, (identifier, revision))

        if (
            expected_target_created_at is not None
            and old["created_at"] != expected_target_created_at
        ):
            raise RevisionConflict("A revisao de destino mudou.")

        # Compatibilidade temporaria com o schema v4.
        if "generation" not in current:
            return update_document(
                connection, identifier, expected_revision,
                title=old["title"], content=old["content"],
                project_id=old["project_id"]
            )

        if revision > current["revision"]:
            raise ValueError("Revisao de destino invalida.")

        if revision == current["revision"]:
            return current

        project_id = old["project_id"]

        if project_id is not None and project_id != current["project_id"]:
            project = get_project(connection, project_id)
            if project["status"] != "active":
                raise ValueError("Projeto arquivado.")

        # O trigger v5 remove as revisoes posteriores.
        # O status atual e a estrutura da pagina sao preservados.
        result = connection.execute("""
            UPDATE documents
            SET title=?, content=?, project_id=?,
                updated_at=?, revision=?
            WHERE id=? AND revision=?
        """, (
            old["title"], old["content"], project_id,
            _now(), revision, identifier, expected_revision
        ))

        if result.rowcount != 1:
            raise RevisionConflict("Revisao divergente.")

        return get_document(connection, identifier)
