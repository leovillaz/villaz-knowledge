"""Testes de domínio e migração com bancos exclusivamente sintéticos."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from villaz_knowledge.database import initialize_database, migrate_v1_to_v2, migrate_v2_to_v3
from villaz_knowledge.knowledge import (RevisionConflict, create_document, create_project,
    document_history, get_document, get_project, list_documents, list_projects,
    restore_revision, set_document_status, set_project_status, update_document, update_project)
from villaz_knowledge.storage import open_database


class TestKnowledge(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        initialize_database(self.db)

    def tearDown(self):
        self.db.close()

    def test_projects_and_documents(self):
        project = create_project(self.db, "Projeto", "Descrição")
        document = create_document(self.db, "Título", "# conteúdo", project["id"])
        standalone = create_document(self.db, "Avulso", "")
        self.assertIsNone(standalone["project_id"])
        self.assertEqual(len(list_documents(self.db)), 2)
        self.assertEqual(len(list_projects(self.db)), 1)
        updated = update_project(self.db, project["id"], name="Novo", description="Outra")
        self.assertEqual(updated["name"], "Novo")
        self.assertEqual(set_project_status(self.db, project["id"], "archived")["status"], "archived")
        self.assertEqual(get_document(self.db, document["id"])["project_id"], project["id"])
        revised = update_document(self.db, document["id"], 1, title="Novo título", content="Texto", expected_generation=1)
        self.assertEqual(revised["project_id"], project["id"])
        self.assertEqual(set_project_status(self.db, project["id"], "active")["status"], "active")
        self.assertTrue(get_project(self.db, project["id"])["created_at"].endswith("+00:00"))
        with self.assertRaises(ValueError):
            create_project(self.db, " ")

    def test_conversation_project_links(self):
        project = create_project(self.db, "Projeto")
        other = create_project(self.db, "Outro")
        self.db.execute("INSERT INTO conversations (id, title) VALUES ('c1', 'Conversa 1')")
        self.db.execute("INSERT INTO conversations (id, title) VALUES ('c2', 'Conversa 2')")
        from villaz_knowledge.knowledge import (conversation_project_count,
            get_conversation_project, link_conversation_project, list_conversation_projects,
            list_project_conversations, unlink_conversation_project)
        link_conversation_project(self.db, "c1", project["id"])
        link_conversation_project(self.db, "c1", other["id"])
        link_conversation_project(self.db, "c2", project["id"])
        self.assertEqual(conversation_project_count(self.db, project["id"]), 2)
        self.assertEqual([row["name"] for row in list_conversation_projects(self.db, "c1")], ["Outro", "Projeto"])
        self.assertEqual([row["id"] for row in list_project_conversations(self.db, project["id"])], ["c1", "c2"])
        self.assertEqual(get_conversation_project(self.db, "c1", project["id"])["conversation_title"], "Conversa 1")
        with self.assertRaises(ValueError):
            link_conversation_project(self.db, "c1", project["id"])
        with self.assertRaises(LookupError):
            link_conversation_project(self.db, "missing", project["id"])
        with self.assertRaises(LookupError):
            link_conversation_project(self.db, "c1", "missing")
        unlink_conversation_project(self.db, "c1", project["id"])
        self.assertEqual(conversation_project_count(self.db, project["id"]), 1)
        with self.assertRaises(LookupError):
            unlink_conversation_project(self.db, "c1", project["id"])

    def test_archived_projects_reject_new_links_and_preserve_existing(self):
        project = create_project(self.db, "Projeto")
        self.db.execute("INSERT INTO conversations (id, title) VALUES ('c1', 'Conversa 1')")
        from villaz_knowledge.knowledge import link_conversation_project, list_project_conversations, set_project_status
        link_conversation_project(self.db, "c1", project["id"])
        set_project_status(self.db, project["id"], "archived")
        self.assertEqual(len(list_project_conversations(self.db, project["id"])), 1)
        self.db.execute("INSERT INTO conversations (id, title) VALUES ('c2', 'Conversa 2')")
        with self.assertRaises(ValueError):
            link_conversation_project(self.db, "c2", project["id"])

    def test_revisions_conflict_trash_and_restore(self):
        doc = create_document(self.db, "Título", "Texto 1")
        identifier = doc["id"]
        self.assertEqual(update_document(self.db, identifier, 1, title="Título", content="Texto 1", expected_generation=1)["revision"], 1)
        self.assertEqual(update_document(self.db, identifier, 1, title="Título", content="Texto 2", expected_generation=1)["revision"], 2)
        with self.assertRaises(RevisionConflict):
            update_document(self.db, identifier, 1, title="Título", content="Perda", expected_generation=1)
        self.assertEqual(set_document_status(self.db, identifier, 2, "trashed", expected_generation=2)["revision"], 3)
        self.assertEqual(update_document(self.db, identifier, 3, title="Título", content="Texto 2", expected_generation=3)["status"], "trashed")
        self.assertEqual(set_document_status(self.db, identifier, 3, "active", expected_generation=3)["revision"], 4)
        self.assertEqual(restore_revision(self.db, identifier, 4, 1, expected_generation=4)["content"], "Texto 1")
        history = document_history(self.db, identifier)
        self.assertEqual([row["revision"] for row in history], [1])
        self.assertEqual(history[0]["content"], "Texto 1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE document_revisions SET content='alterado' WHERE document_id=?", (identifier,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("DELETE FROM document_revisions WHERE document_id=?", (identifier,))

    def test_foreign_keys_and_rollback(self):
        with self.assertRaises(sqlite3.IntegrityError):
            create_document(self.db, "Título", "Texto", "inexistente")
        self.assertEqual(list_documents(self.db), [])
        doc = create_document(self.db, "Título", "Texto")
        with self.assertRaises(sqlite3.IntegrityError):
            update_document(self.db, doc["id"], 1, title="Novo", content="Alterado", project_id="inexistente", expected_generation=1)
        self.assertEqual(get_document(self.db, doc["id"])["revision"], 1)
        self.assertEqual(len(document_history(self.db, doc["id"])), 1)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.db.execute("BEGIN")
        create_project(self.db, "Temporário")
        self.db.rollback()
        self.assertEqual(list_projects(self.db), [])

    def test_failure_after_document_update_rolls_back(self):
        doc = create_document(self.db, "Título", "Original")
        self.db.execute("""CREATE TRIGGER fail_revision BEFORE INSERT ON document_revisions
                           WHEN NEW.revision = 2 BEGIN SELECT RAISE(ABORT, 'falha'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            update_document(self.db, doc["id"], 1, title="Novo", content="Novo", expected_generation=1)
        self.assertEqual(get_document(self.db, doc["id"])["content"], "Original")
        self.assertEqual(len(document_history(self.db, doc["id"])), 1)

    def test_stale_revision_with_separate_connections(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sintetico.sqlite"
            with closing(open_database(path)) as first, closing(open_database(path)) as second:
                doc = create_document(first, "Título", "Original")
                stale = get_document(second, doc["id"])["revision"]
                update_document(first, doc["id"], 1, title="Título", content="Atualizado", expected_generation=1)
                with self.assertRaises(RevisionConflict):
                    update_document(second, doc["id"], stale, title="Título", content="Obsoleto", expected_generation=stale)
                self.assertEqual(get_document(second, doc["id"])["content"], "Atualizado")


class TestMigration(unittest.TestCase):
    def make_v1(self, path):
        db = sqlite3.connect(path)
        db.executescript("""
            CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT, created_at REAL, updated_at REAL, current_node_id TEXT, raw_json TEXT);
            CREATE TABLE message_nodes (conversation_id TEXT, node_id TEXT, parent_node_id TEXT, role TEXT, content_type TEXT, text_content TEXT, child_order INTEGER);
            CREATE VIRTUAL TABLE message_search USING fts5(conversation_id UNINDEXED, node_id UNINDEXED, text_content);
            CREATE TRIGGER sync_insert AFTER INSERT ON message_nodes BEGIN
                INSERT INTO message_search VALUES (NEW.conversation_id, NEW.node_id, NEW.text_content);
            END;
            INSERT INTO conversations VALUES ('c', 'sintética', NULL, NULL, 'n', '{}');
            INSERT INTO message_nodes VALUES ('c', 'n', NULL, 'user', 'text', 'palavrasintetica', NULL);
            PRAGMA user_version = 1;
        """)
        return db

    def test_explicit_migration_preserves_conversation_and_fts(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "v1.sqlite"
            with closing(self.make_v1(path)):
                pass
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                open_database(path)
            self.assertEqual(path.read_bytes(), before)
            with closing(sqlite3.connect(path)) as db:
                migrate_v1_to_v2(db)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
                migrate_v2_to_v3(db)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT title FROM conversations").fetchone()[0], "sintética")
                self.assertEqual(db.execute("SELECT node_id FROM message_search WHERE message_search MATCH 'palavrasintetica'").fetchone()[0], "n")
                db.execute("INSERT INTO message_nodes VALUES ('c', 'n2', 'n', 'user', 'text', 'novapalavra', 0)")
                self.assertEqual(db.execute("SELECT node_id FROM message_search WHERE message_search MATCH 'novapalavra'").fetchone()[0], "n2")
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaises(ValueError):
                open_database(path)

    def test_migration_failure_is_atomic(self):
        with closing(self.make_v1(":memory:")) as db:
            db.execute("CREATE TABLE documents (id TEXT)")
            db.commit()
            with self.assertRaises(sqlite3.OperationalError):
                migrate_v1_to_v2(db)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='projects'").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
