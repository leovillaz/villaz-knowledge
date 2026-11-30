"""Consultas testadas exclusivamente com dados sintéticos."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from villaz_knowledge.queries import InvalidSearch, conversation_paths, open_readonly, search_messages
from villaz_knowledge.storage import open_database, save_conversation


class TestQueries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "banco # sintético.sqlite"
        with closing(open_database(self.path)) as db:
            save_conversation(db, {"id": "c", "title": "Conversa sintética", "current_node_id": "a", "raw": {}}, [
                {"node_id": "root"},
                {"node_id": "a", "parent_node_id": "root", "child_order": 0, "role": "user", "content_type": "text", "text_content": "Progressão de teste"},
                {"node_id": "b", "parent_node_id": "a", "child_order": 0, "role": "assistant", "content_type": "text", "text_content": "Resposta posterior"},
                {"node_id": "c", "parent_node_id": "root", "child_order": 1, "role": "user", "content_type": "text", "text_content": "Alternativa"},
            ])

    def tearDown(self):
        self.tmp.cleanup()

    def test_search_and_invalid_queries(self):
        with closing(open_readonly(self.path)) as db:
            results = search_messages(db, "progressao")
            self.assertEqual(len(results), 1)
            self.assertEqual((results[0]["title"], results[0]["node_id"]), ("Conversa sintética", "a"))
            self.assertIn("Progressão", results[0]["excerpt"])
            self.assertEqual(search_messages(db, " "), [])
            self.assertEqual(search_messages(db, "palavrainexistente"), [])
            with self.assertRaises(InvalidSearch):
                search_messages(db, '"')
            with self.assertRaises(InvalidSearch):
                search_messages(db, "x' OR 1=1 --")
            self.assertEqual(db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)

    def test_current_path_and_branches(self):
        with closing(open_readonly(self.path)) as db:
            title, paths, current = conversation_paths(db, "c")
            self.assertEqual(title, "Conversa sintética")
            self.assertEqual([[node["node_id"] for node in path] for path in paths],
                             [["root", "a"], ["root", "a", "b"], ["root", "c"]])
            self.assertEqual(current, 0)
            with self.assertRaises(LookupError):
                conversation_paths(db, "inexistente")

    def test_read_only_and_missing_path(self):
        with closing(open_readonly(self.path)) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM conversations")
        missing = self.path.parent / "missing.sqlite"
        with self.assertRaises(FileNotFoundError):
            open_readonly(missing)
        self.assertFalse(missing.exists())

    def test_reject_incompatible_schema(self):
        path = self.path.parent / "other.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE other (id TEXT)")
        with self.assertRaises(ValueError):
            open_readonly(path)


if __name__ == "__main__":
    unittest.main()
