"""Inicialização do banco de dados VillaZ Knowledge."""

import sqlite3

from villaz_knowledge.core_schema import create_core_schema, create_default_workspace, migrate_v3_to_v4

from villaz_knowledge.revision_schema import (
    install_revision_schema, migrate_v4_to_v5,
)

SCHEMA_VERSION = 5

DOMAIN_SCHEMA = (
    """CREATE TABLE projects (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active', 'archived'))
    )""",
    """CREATE TABLE documents (
        id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL CHECK(length(trim(title)) > 0),
        content TEXT NOT NULL, project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active', 'trashed')),
        revision INTEGER NOT NULL CHECK(revision > 0)
    )""",
    """CREATE TABLE document_revisions (
        document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
        revision INTEGER NOT NULL CHECK(revision > 0),
        title TEXT NOT NULL CHECK(length(trim(title)) > 0), content TEXT NOT NULL,
        project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
        status TEXT NOT NULL CHECK(status IN ('active', 'trashed')),
        created_at TEXT NOT NULL, PRIMARY KEY(document_id, revision)
    )""",
    """CREATE TRIGGER document_revisions_no_update BEFORE UPDATE ON document_revisions
       BEGIN SELECT RAISE(ABORT, 'Revisões são imutáveis'); END""",
    """CREATE TRIGGER document_revisions_no_delete BEFORE DELETE ON document_revisions
       BEGIN SELECT RAISE(ABORT, 'Revisões são imutáveis'); END""",
)

CONVERSATION_PROJECT_SCHEMA = (
    """CREATE TABLE conversation_projects (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        PRIMARY KEY (project_id, conversation_id)
    )""",
    "CREATE INDEX conversation_projects_by_conversation ON conversation_projects(conversation_id)",
)


def migrate_v1_to_v2(connection: sqlite3.Connection) -> None:
    """Evolui explicitamente um banco v1, de forma atômica, sem commits implícitos."""
    if connection.in_transaction:
        raise ValueError("Encerre a transação antes da migração.")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise ValueError("A migração requer esquema versão 1.")
    connection.execute("BEGIN IMMEDIATE")
    try:
        # Exigir as tabelas de origem impede migrar um banco vazio rotulado v1.
        for table in ("conversations", "message_nodes", "message_search"):
            connection.execute(f"SELECT 1 FROM {table} LIMIT 0")
        for statement in DOMAIN_SCHEMA:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def migrate_v2_to_v3(connection: sqlite3.Connection) -> None:
    """Adiciona associações entre projetos e conversas de forma atômica."""
    if connection.in_transaction:
        raise ValueError("Encerre a transação antes da migração.")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 2:
        raise ValueError("A migração requer esquema versão 2.")
    expected = {"conversations", "message_nodes", "message_search", "projects",
                "documents", "document_revisions"}
    objects = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
    ) if not row[0].startswith("sqlite_")}
    if not expected.issubset(objects) or "conversation_projects" in objects:
        raise ValueError("Esquema v2 inesperado para migração.")
    connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in CONVERSATION_PROJECT_SCHEMA:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 3")
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def check_schema(connection: sqlite3.Connection) -> bool:
    """Valida a versão antes de alterar qualquer configuração persistente."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    objects = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
    ).fetchone()
    if version == SCHEMA_VERSION and objects:
        return True
    if version == 0 and not objects:
        return False
    raise ValueError(f"Esquema SQLite incompatível (versão {version}).")


def initialize_database(connection: sqlite3.Connection) -> None:
    """Cria o esquema e os mecanismos de indexação."""

    if connection.in_transaction:
        raise ValueError("Inicialização não pode ocorrer dentro de transação.")
    initialized = check_schema(connection)
    connection.execute("PRAGMA foreign_keys = ON")
    if not connection.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError("Não foi possível habilitar chaves estrangeiras.")
    if initialized:
        return

    try:
        connection.executescript("""
        BEGIN;
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            created_at REAL,
            updated_at REAL,
            current_node_id TEXT,
            raw_json TEXT
        );

        CREATE TABLE IF NOT EXISTS message_nodes (
            conversation_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            parent_node_id TEXT,
            child_order INTEGER,
            role TEXT,
            content_type TEXT,
            text_content TEXT,

            PRIMARY KEY (conversation_id, node_id),

            FOREIGN KEY (conversation_id)
                REFERENCES conversations(id)
                ON DELETE CASCADE
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS message_search
        USING fts5(
            conversation_id UNINDEXED,
            node_id UNINDEXED,
            text_content,
            tokenize='unicode61 remove_diacritics 2'
        );

        CREATE TRIGGER IF NOT EXISTS message_nodes_ai
        AFTER INSERT ON message_nodes
        BEGIN
            INSERT INTO message_search (
                conversation_id, node_id, text_content
            )
            SELECT
                NEW.conversation_id,
                NEW.node_id,
                NEW.text_content
            WHERE NEW.role IN ('user', 'assistant')
              AND NEW.content_type IN (
                  'text', 'multimodal_text'
              )
              AND NEW.text_content IS NOT NULL
              AND trim(NEW.text_content) <> '';
        END;

        CREATE TRIGGER IF NOT EXISTS message_nodes_au
        AFTER UPDATE ON message_nodes
        BEGIN
            DELETE FROM message_search
            WHERE conversation_id = OLD.conversation_id
              AND node_id = OLD.node_id;

            INSERT INTO message_search (
                conversation_id, node_id, text_content
            )
            SELECT
                NEW.conversation_id,
                NEW.node_id,
                NEW.text_content
            WHERE NEW.role IN ('user', 'assistant')
              AND NEW.content_type IN (
                  'text', 'multimodal_text'
              )
              AND NEW.text_content IS NOT NULL
              AND trim(NEW.text_content) <> '';
        END;

        CREATE TRIGGER IF NOT EXISTS message_nodes_ad
        AFTER DELETE ON message_nodes
        BEGIN
            DELETE FROM message_search
            WHERE conversation_id = OLD.conversation_id
              AND node_id = OLD.node_id;
        END;
    """)
        for statement in DOMAIN_SCHEMA:
            connection.execute(statement)
        for statement in CONVERSATION_PROJECT_SCHEMA:
            connection.execute(statement)
        create_core_schema(connection)
        create_default_workspace(connection)
        install_revision_schema(connection)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
