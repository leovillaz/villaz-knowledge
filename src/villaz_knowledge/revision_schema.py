"""Schema v5: versionamento linear e controle de concorrencia."""

from villaz_knowledge.core_schema import _validate_v3


REVISION_SCHEMA = (
    """CREATE TABLE document_generations (
        document_id TEXT PRIMARY KEY NOT NULL
            REFERENCES documents(id) ON DELETE RESTRICT,
        generation INTEGER NOT NULL CHECK(
            typeof(generation) = 'integer' AND generation >= 1
        )
    )""",

    """CREATE TRIGGER document_generation_insert
        AFTER INSERT ON documents
        BEGIN
            INSERT INTO document_generations
                (document_id, generation)
            VALUES (NEW.id, 1);
        END""",

    """CREATE TRIGGER document_generation_update
        AFTER UPDATE OF title, content, project_id, status, revision
        ON documents
        WHEN NEW.title IS NOT OLD.title
          OR NEW.content IS NOT OLD.content
          OR NEW.project_id IS NOT OLD.project_id
          OR NEW.status IS NOT OLD.status
          OR NEW.revision IS NOT OLD.revision
        BEGIN
            UPDATE document_generations
            SET generation = generation + 1
            WHERE document_id = NEW.id;
        END""",

    """CREATE TRIGGER document_revisions_no_delete
        BEFORE DELETE ON document_revisions
        WHEN NOT EXISTS (
            SELECT 1 FROM documents
            WHERE id = OLD.document_id
              AND revision < OLD.revision
        )
        BEGIN
            SELECT RAISE(
                ABORT, 'Revisao protegida contra exclusao'
            );
        END""",

    """CREATE TRIGGER document_revision_restore_guard
        BEFORE UPDATE OF revision ON documents
        WHEN NEW.revision < OLD.revision
        BEGIN
            SELECT CASE WHEN NOT EXISTS (
                SELECT 1 FROM document_revisions
                WHERE document_id = NEW.id
                  AND revision = NEW.revision
                  AND title IS NEW.title
                  AND content IS NEW.content
                  AND project_id IS NEW.project_id
            ) OR NEW.status IS NOT OLD.status
            THEN RAISE(
                ABORT, 'Restauracao de revisao invalida'
            ) END;
        END""",

    """CREATE TRIGGER document_revision_truncate
        AFTER UPDATE OF revision ON documents
        WHEN NEW.revision < OLD.revision
        BEGIN
            DELETE FROM document_revisions
            WHERE document_id = NEW.id
              AND revision > NEW.revision;
        END""",
)


def install_revision_schema(connection):
    """Instala as estruturas dentro da transacao do chamador."""

    if not connection.in_transaction:
        raise ValueError("Transacao ativa obrigatoria.")

    connection.execute(
        "DROP TRIGGER document_revisions_no_delete"
    )

    for statement in REVISION_SCHEMA:
        connection.execute(statement)

    connection.execute("""
        INSERT INTO document_generations
            (document_id, generation)
        SELECT id, 1 FROM documents
    """)


def migrate_v4_to_v5(connection):
    """Migra explicitamente o schema v4 sem apagar revisoes."""

    if connection.in_transaction:
        raise ValueError("Encerre a transacao antes da migracao.")

    if not connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:
        raise ValueError("Chaves estrangeiras desabilitadas.")

    connection.execute("BEGIN IMMEDIATE")

    try:
        if connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0] != 4:
            raise ValueError("A migracao requer schema v4.")

        _validate_v3(connection)

        required = {
            "workspaces", "pages", "tags", "page_tags",
            "page_references", "page_conversations",
            "pages_search"
        }

        objects = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master"
            )
        }

        if not required.issubset(objects):
            raise ValueError("Estrutura v4 incompleta.")

        if "document_generations" in objects:
            raise ValueError("Estrutura v5 ja existente.")

        if connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchone() is not None:
            raise ValueError("Banco de origem inconsistente.")

        install_revision_schema(connection)

        if connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchone() is not None:
            raise ValueError("Migracao gerou inconsistencias.")

        connection.execute("PRAGMA user_version = 5")
        connection.commit()

    except Exception:
        connection.rollback()
        raise
