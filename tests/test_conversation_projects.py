"""Contratos do relacionamento conversa-projeto com dados sintéticos."""

import sqlite3
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path

from villaz_knowledge.database import migrate_v1_to_v2, migrate_v2_to_v3
from villaz_knowledge.knowledge import (
    create_project, link_conversation_project, list_project_conversations,
)
from villaz_knowledge.storage import open_database, save_conversation
from villaz_knowledge.domain_database import open_domain_database


class TestConversationProjectIntegrity(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        from villaz_knowledge.database import initialize_database
        initialize_database(self.db)
        self.project = create_project(self.db, "Projeto")
        self.db.execute("INSERT INTO conversations (id, title, raw_json) VALUES ('c', 'Conversa', '{\"raw\":true}')")

    def tearDown(self):
        self.db.close()

    def test_history_is_not_copied_or_changed(self):
        save_conversation(self.db, {"id": "c2", "title": "Outra", "raw": {"original": [1]}},
                          [{"node_id": "root"}])
        before = self.db.execute("SELECT raw_json FROM conversations WHERE id='c2'").fetchone()[0]
        link_conversation_project(self.db, "c2", self.project["id"])
        self.assertEqual(self.db.execute("SELECT raw_json FROM conversations WHERE id='c2'").fetchone()[0], before)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_nodes WHERE conversation_id='c2'").fetchone()[0], 1)

    def test_atomic_rollback_and_foreign_keys(self):
        self.db.execute("CREATE TRIGGER fail_link BEFORE INSERT ON conversation_projects BEGIN SELECT RAISE(ABORT, 'falha'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            link_conversation_project(self.db, "c", self.project["id"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversation_projects").fetchone()[0], 0)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_domain_authorizer_allows_links_but_blocks_history(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.sqlite"
            with closing(open_database(path)) as db:
                project = create_project(db, "Projeto")
                db.execute("INSERT INTO conversations (id, title) VALUES ('c', 'Conversa')")
                db.commit()
            with closing(open_domain_database(path)) as db:
                link_conversation_project(db, "c", project["id"])
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute("UPDATE conversations SET title='alterada' WHERE id='c'")


class TestV2ToV3Migration(unittest.TestCase):
    def make_v2(self, connection):
        connection.executescript("""
            CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT, created_at REAL, updated_at REAL, current_node_id TEXT, raw_json TEXT);
            CREATE TABLE message_nodes (conversation_id TEXT NOT NULL, node_id TEXT NOT NULL, parent_node_id TEXT, child_order INTEGER, role TEXT, content_type TEXT, text_content TEXT, PRIMARY KEY (conversation_id, node_id));
            CREATE VIRTUAL TABLE message_search USING fts5(conversation_id UNINDEXED, node_id UNINDEXED, text_content);
            CREATE TABLE projects (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, status TEXT NOT NULL);
            CREATE TABLE documents (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, project_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL);
            CREATE TABLE document_revisions (document_id TEXT NOT NULL, revision INTEGER NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, project_id TEXT, status TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(document_id, revision));
            INSERT INTO conversations VALUES ('c', 'Sintética', NULL, NULL, NULL, '{"original":true}');
            INSERT INTO message_nodes VALUES ('c', 'n', NULL, NULL, 'user', 'text', 'preservar fts');
            INSERT INTO message_search VALUES ('c', 'n', 'preservar fts');
            PRAGMA user_version = 2;
        """)

    def test_migration_preserves_history_fts_and_is_explicit(self):
        with closing(sqlite3.connect(":memory:")) as db:
            self.make_v2(db)
            db.commit()
            db.execute("BEGIN")
            with self.assertRaises(ValueError):
                migrate_v2_to_v3(db)
            db.rollback()
            migrate_v2_to_v3(db)
            self.assertEqual(db.execute("SELECT raw_json FROM conversations").fetchone()[0], '{"original":true}')
            self.assertEqual(db.execute("SELECT node_id FROM message_search WHERE message_search MATCH 'preservar'").fetchone()[0], "n")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_unexpected_v2_migration_rolls_back(self):
        with closing(sqlite3.connect(":memory:")) as db:
            self.make_v2(db)
            db.commit()
            db.execute("CREATE TABLE conversation_projects (project_id TEXT, conversation_id TEXT)")
            db.commit()
            with self.assertRaises(ValueError):
                migrate_v2_to_v3(db)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
