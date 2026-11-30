"""Contratos de armazenamento usando exclusivamente dados sintéticos."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from villaz_knowledge.database import SCHEMA_VERSION, initialize_database
from villaz_knowledge.storage import open_database, save_conversation


class TestStorageContract(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        initialize_database(self.db)
        self.raw = {"mapping": {"root": {"message": None}, "a": {"message": {"parts": ["Olá", {"tipo": "imagem"}]}, "extra": {"x": 1}}, "b": {"message": None}}, "unknown": [1, 2]}
        self.conversation = {"id": "c", "current_node_id": "a", "raw": self.raw}
        self.nodes = [
            {"node_id": "root"},
            {"node_id": "a", "parent_node_id": "root", "child_order": 0, "role": "user", "content_type": "text", "text_content": "Olá"},
            {"node_id": "b", "parent_node_id": "root", "child_order": 1},
        ]

    def tearDown(self):
        self.db.close()

    def test_preserves_original_and_branch_order(self):
        save_conversation(self.db, self.conversation, self.nodes)
        raw, current = self.db.execute("SELECT raw_json, current_node_id FROM conversations").fetchone()
        self.assertEqual(json.loads(raw), self.raw)
        self.assertEqual(current, "a")
        self.assertEqual(self.db.execute("SELECT node_id FROM message_nodes WHERE parent_node_id = 'root' ORDER BY child_order").fetchall(), [("a",), ("b",)])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_invalid_graphs_are_rejected(self):
        cases = [
            ([{"node_id": "x", "parent_node_id": "missing", "child_order": 0}], None),
            ([{"node_id": "x", "parent_node_id": "y", "child_order": 0}, {"node_id": "y", "parent_node_id": "x", "child_order": 0}], None),
            ([{"node_id": "x"}, {"node_id": "x"}], None),
            ([{"node_id": "x"}, {"node_id": "y", "parent_node_id": "x", "child_order": 1}], None),
            ([{"node_id": "x"}], "missing"),
        ]
        for nodes, current in cases:
            with self.subTest(nodes=nodes), self.assertRaises(ValueError):
                save_conversation(self.db, {"id": "c", "raw": {}, "current_node_id": current}, nodes)
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)

    def test_failure_rolls_back_rows_and_fts(self):
        nodes = self.nodes + [{"node_id": "bad", "parent_node_id": "root", "child_order": 2, "text_content": object()}]
        with self.assertRaises(sqlite3.ProgrammingError):
            save_conversation(self.db, self.conversation, nodes)
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_nodes").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_search").fetchone()[0], 0)

    def test_save_participates_in_outer_rollback(self):
        self.db.execute("BEGIN")
        save_conversation(self.db, self.conversation, self.nodes)
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_search").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)

    def test_fts_eligibility_changes(self):
        save_conversation(self.db, self.conversation, self.nodes)
        def count():
            return self.db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'ola'").fetchone()[0]
        self.assertEqual(count(), 1)
        self.db.execute("UPDATE message_nodes SET role='tool' WHERE node_id='a'")
        self.assertEqual(count(), 0)
        self.db.execute("UPDATE message_nodes SET role='assistant', content_type='thoughts' WHERE node_id='a'")
        self.assertEqual(count(), 0)
        self.db.execute("UPDATE message_nodes SET content_type='multimodal_text' WHERE node_id='a'")
        self.assertEqual(count(), 1)

    def test_version_and_wal(self):
        with TemporaryDirectory() as folder:
            with closing(open_database(Path(folder) / 'new.sqlite')) as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
                self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_incompatible_database_is_not_changed(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'old.sqlite'
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE old (value TEXT)')
                db.execute("INSERT INTO old VALUES ('synthetic')")
                db.commit()
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'incompatível'):
                open_database(path)
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
