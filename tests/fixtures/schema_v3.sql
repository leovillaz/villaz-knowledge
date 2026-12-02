-- Schema v3 sintético congelado para testes; sem dados reais.
PRAGMA foreign_keys=ON;
CREATE TABLE conversation_projects (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        PRIMARY KEY (project_id, conversation_id)
    );
CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            created_at REAL,
            updated_at REAL,
            current_node_id TEXT,
            raw_json TEXT
        );
CREATE TABLE document_revisions (
        document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
        revision INTEGER NOT NULL CHECK(revision > 0),
        title TEXT NOT NULL CHECK(length(trim(title)) > 0), content TEXT NOT NULL,
        project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
        status TEXT NOT NULL CHECK(status IN ('active', 'trashed')),
        created_at TEXT NOT NULL, PRIMARY KEY(document_id, revision)
    );
CREATE TABLE documents (
        id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL CHECK(length(trim(title)) > 0),
        content TEXT NOT NULL, project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active', 'trashed')),
        revision INTEGER NOT NULL CHECK(revision > 0)
    );
CREATE TABLE message_nodes (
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
CREATE VIRTUAL TABLE message_search
        USING fts5(
            conversation_id UNINDEXED,
            node_id UNINDEXED,
            text_content,
            tokenize='unicode61 remove_diacritics 2'
        );
CREATE TABLE projects (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active', 'archived'))
    );
CREATE INDEX conversation_projects_by_conversation ON conversation_projects(conversation_id);
CREATE TRIGGER document_revisions_no_delete BEFORE DELETE ON document_revisions
       BEGIN SELECT RAISE(ABORT, 'Revisões são imutáveis'); END;
CREATE TRIGGER document_revisions_no_update BEFORE UPDATE ON document_revisions
       BEGIN SELECT RAISE(ABORT, 'Revisões são imutáveis'); END;
CREATE TRIGGER message_nodes_ad
        AFTER DELETE ON message_nodes
        BEGIN
            DELETE FROM message_search
            WHERE conversation_id = OLD.conversation_id
              AND node_id = OLD.node_id;
        END;
CREATE TRIGGER message_nodes_ai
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
CREATE TRIGGER message_nodes_au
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
PRAGMA user_version=3;
