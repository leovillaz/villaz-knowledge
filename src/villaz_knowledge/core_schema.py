"""Estruturas aditivas do Knowledge Core e migração explícita do schema v3."""

import sqlite3
from contextlib import nullcontext
from datetime import datetime, timezone
from uuid import uuid4


CORE_SCHEMA = (
    """CREATE TABLE workspaces (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        name_key TEXT NOT NULL UNIQUE CHECK(length(name_key) > 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE pages (
        document_id TEXT PRIMARY KEY NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
        workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE RESTRICT,
        parent_id TEXT, position INTEGER NOT NULL CHECK(position >= 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        UNIQUE(workspace_id, document_id),
        FOREIGN KEY(workspace_id, parent_id) REFERENCES pages(workspace_id, document_id) ON DELETE RESTRICT,
        CHECK(parent_id IS NULL OR parent_id <> document_id)
    )""",
    "CREATE INDEX pages_tree ON pages(workspace_id, parent_id, position, document_id)",
    """CREATE TABLE tags (
        id TEXT PRIMARY KEY NOT NULL, workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE RESTRICT,
        name TEXT NOT NULL CHECK(length(trim(name)) > 0), name_key TEXT NOT NULL CHECK(length(name_key) > 0),
        UNIQUE(workspace_id, name_key), UNIQUE(workspace_id, id)
    )""",
    """CREATE TABLE page_tags (
        workspace_id TEXT NOT NULL, page_id TEXT NOT NULL, tag_id TEXT NOT NULL,
        PRIMARY KEY(page_id, tag_id),
        FOREIGN KEY(workspace_id, page_id) REFERENCES pages(workspace_id, document_id) ON DELETE RESTRICT,
        FOREIGN KEY(workspace_id, tag_id) REFERENCES tags(workspace_id, id) ON DELETE RESTRICT
    )""",
    "CREATE INDEX page_tags_by_tag ON page_tags(tag_id, page_id)",
    """CREATE TABLE page_references (
        workspace_id TEXT NOT NULL, source_id TEXT NOT NULL, target_id TEXT NOT NULL,
        PRIMARY KEY(source_id, target_id), CHECK(source_id <> target_id),
        FOREIGN KEY(workspace_id, source_id) REFERENCES pages(workspace_id, document_id) ON DELETE RESTRICT,
        FOREIGN KEY(workspace_id, target_id) REFERENCES pages(workspace_id, document_id) ON DELETE RESTRICT
    )""",
    "CREATE INDEX page_references_by_target ON page_references(target_id, source_id)",
    """CREATE TABLE page_conversations (
        page_id TEXT NOT NULL REFERENCES pages(document_id) ON DELETE RESTRICT,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE RESTRICT,
        created_at TEXT NOT NULL, PRIMARY KEY(page_id, conversation_id)
    )""",
    "CREATE INDEX page_conversations_by_conversation ON page_conversations(conversation_id, page_id)",
    """CREATE VIRTUAL TABLE pages_search USING fts5(
        document_id UNINDEXED, workspace_id UNINDEXED, title, content,
        tokenize='unicode61 remove_diacritics 2'
    )""",
    """CREATE TRIGGER pages_search_page_insert AFTER INSERT ON pages BEGIN
        INSERT INTO pages_search(document_id, workspace_id, title, content)
        SELECT NEW.document_id, NEW.workspace_id, title, content FROM documents
        WHERE id=NEW.document_id AND status='active';
    END""",
    """CREATE TRIGGER pages_search_page_delete AFTER DELETE ON pages BEGIN
        DELETE FROM pages_search WHERE document_id=OLD.document_id;
    END""",
    """CREATE TRIGGER pages_search_page_update AFTER UPDATE OF workspace_id ON pages BEGIN
        DELETE FROM pages_search WHERE document_id=OLD.document_id;
        INSERT INTO pages_search(document_id, workspace_id, title, content)
        SELECT NEW.document_id, NEW.workspace_id, title, content FROM documents
        WHERE id=NEW.document_id AND status='active';
    END""",
    """CREATE TRIGGER pages_search_document_update AFTER UPDATE OF title, content, status ON documents BEGIN
        DELETE FROM pages_search WHERE document_id=OLD.id;
        INSERT INTO pages_search(document_id, workspace_id, title, content)
        SELECT NEW.id, workspace_id, NEW.title, NEW.content FROM pages
        WHERE document_id=NEW.id AND NEW.status='active';
    END""",
)


def _validate_v3(connection: sqlite3.Connection) -> None:
    """Recusa estruturas incompletas antes de executar qualquer DDL da migração."""
    expected_columns = {
        'conversations': ('id', 'title', 'created_at', 'updated_at', 'current_node_id', 'raw_json'),
        'message_nodes': ('conversation_id', 'node_id', 'parent_node_id', 'child_order',
                          'role', 'content_type', 'text_content'),
        'projects': ('id', 'name', 'description', 'created_at', 'updated_at', 'status'),
        'documents': ('id', 'title', 'content', 'project_id', 'created_at', 'updated_at', 'status', 'revision'),
        'document_revisions': ('document_id', 'revision', 'title', 'content', 'project_id', 'status', 'created_at'),
        'conversation_projects': ('project_id', 'conversation_id', 'created_at'),
        'message_search': ('conversation_id', 'node_id', 'text_content'),
    }
    expected_pk = {
        'conversations': ('id',), 'message_nodes': ('conversation_id', 'node_id'),
        'projects': ('id',), 'documents': ('id',),
        'document_revisions': ('document_id', 'revision'),
        'conversation_projects': ('project_id', 'conversation_id'),
    }
    expected_fks = {
        'message_nodes': {('conversation_id', 'conversations', 'id', 'CASCADE')},
        'documents': {('project_id', 'projects', 'id', 'RESTRICT')},
        'document_revisions': {('document_id', 'documents', 'id', 'RESTRICT'),
                               ('project_id', 'projects', 'id', 'RESTRICT')},
        'conversation_projects': {('project_id', 'projects', 'id', 'CASCADE'),
                                  ('conversation_id', 'conversations', 'id', 'CASCADE')},
    }
    for table, columns in expected_columns.items():
        info = connection.execute(f'PRAGMA table_info({table})').fetchall()
        if tuple(row[1] for row in info) != columns:
            raise ValueError(f'Estrutura v3 incompatível: {table}.')
        if table in expected_pk:
            primary_key = tuple(row[1] for row in sorted((row for row in info if row[5]), key=lambda row: row[5]))
            if primary_key != expected_pk[table]:
                raise ValueError(f'Chave primária v3 incompatível: {table}.')
        if table in expected_fks:
            foreign_keys = {(row[3], row[2], row[4], row[6]) for row in
                            connection.execute(f'PRAGMA foreign_key_list({table})')}
            if foreign_keys != expected_fks[table]:
                raise ValueError(f'Chaves estrangeiras v3 incompatíveis: {table}.')
    objects = {(row[0], row[1]): row[2] for row in connection.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    required_trigger_parts = {
        'message_nodes_ai': ('after insert on message_nodes', 'insert into message_search', "new.role in", "new.content_type in"),
        'message_nodes_au': ('after update on message_nodes', 'delete from message_search', 'insert into message_search', "new.role in", "new.content_type in"),
        'message_nodes_ad': ('after delete on message_nodes', 'delete from message_search', 'old.conversation_id', 'old.node_id'),
        'document_revisions_no_update': ('before update on document_revisions', 'raise(abort'),
        'document_revisions_no_delete': ('before delete on document_revisions', 'raise(abort'),
    }
    for name, parts in required_trigger_parts.items():
        sql = ' '.join((objects.get(('trigger', name)) or '').lower().split())
        if not all(part in sql for part in parts):
            raise ValueError(f'Trigger v3 incompatível: {name}.')
    if ('index', 'conversation_projects_by_conversation') not in objects:
        raise ValueError('Índice de associações v3 ausente.')
    columns = tuple(row[2] for row in connection.execute('PRAGMA index_info(conversation_projects_by_conversation)'))
    if columns != ('conversation_id',):
        raise ValueError('Índice de associações v3 incompatível.')
    search_sql = (objects.get(('table', 'message_search')) or '').lower()
    if 'using fts5' not in ' '.join(search_sql.split()) or 'unicode61 remove_diacritics 2' not in search_sql:
        raise ValueError('Índice FTS v3 incompatível.')


def create_core_schema(connection: sqlite3.Connection) -> None:
    """Cria estruturas dentro da transação existente do chamador."""
    if not connection.in_transaction:
        raise ValueError('É necessária uma transação ativa.')
    for statement in CORE_SCHEMA:
        connection.execute(statement)


def create_default_workspace(connection: sqlite3.Connection) -> str:
    """Cria o workspace inicial dentro da transação de inicialização ou migração."""
    if not connection.in_transaction:
        raise ValueError('É necessária uma transação ativa.')
    now = datetime.now(timezone.utc).isoformat(timespec='microseconds')
    identifier = str(uuid4())
    connection.execute('INSERT INTO workspaces VALUES (?, ?, ?, ?, ?)',
                       (identifier, 'Principal', 'principal', now, now))
    return identifier


def rebuild_pages_search(connection: sqlite3.Connection) -> None:
    """Reconstrói a projeção FTS sem confirmar a transação externa do chamador."""
    if not connection.execute('PRAGMA foreign_keys').fetchone()[0]:
        raise ValueError('Habilite as chaves estrangeiras antes da reconstrução.')
    connection.execute('SAVEPOINT rebuild_pages_search')
    try:
        maintenance = getattr(connection, '_rebuild_fts', nullcontext)
        with maintenance():
            connection.execute('DELETE FROM pages_search')
            connection.execute("""INSERT INTO pages_search (document_id, workspace_id, title, content)
                SELECT p.document_id, p.workspace_id, d.title, d.content
                FROM pages AS p JOIN documents AS d ON d.id = p.document_id
                WHERE d.status = 'active'""")
            connection.execute('RELEASE SAVEPOINT rebuild_pages_search')
    except Exception:
        connection.execute('ROLLBACK TO SAVEPOINT rebuild_pages_search')
        connection.execute('RELEASE SAVEPOINT rebuild_pages_search')
        raise


def migrate_v3_to_v4(connection: sqlite3.Connection) -> None:
    """Migra explicitamente uma conexão v3, preservando os registros anteriores."""
    if connection.in_transaction:
        raise ValueError('Encerre a transação antes da migração.')
    if not connection.execute('PRAGMA foreign_keys').fetchone()[0]:
        raise ValueError('Habilite as chaves estrangeiras antes da migração.')
    connection.execute('BEGIN IMMEDIATE')
    try:
        if connection.execute('PRAGMA user_version').fetchone()[0] != 3:
            raise ValueError('A migração requer esquema versão 3.')
        objects = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
        required = {'conversations', 'message_nodes', 'message_search', 'projects',
                    'documents', 'document_revisions', 'conversation_projects'}
        forbidden = {'workspaces', 'pages', 'tags', 'page_tags', 'page_references',
                     'page_conversations', 'pages_search'}
        if not required.issubset(objects) or forbidden & objects:
            raise ValueError('Esquema v3 inesperado para migração.')
        _validate_v3(connection)
        if connection.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('O banco contém violações de chave estrangeira.')
        create_core_schema(connection)
        now = datetime.now(timezone.utc).isoformat(timespec='microseconds')
        workspace_id = create_default_workspace(connection)
        rows = connection.execute('SELECT id, created_at FROM documents ORDER BY created_at, id').fetchall()
        connection.executemany(
            'INSERT INTO pages VALUES (?, ?, NULL, ?, ?, ?)',
            [(row[0], workspace_id, position, row[1], now) for position, row in enumerate(rows)],
        )
        if connection.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('A migração gerou violação de chave estrangeira.')
        connection.execute('PRAGMA user_version = 4')
        connection.commit()
    except Exception:
        connection.rollback()
        raise
