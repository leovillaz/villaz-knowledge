"""Testes do importador com dados inventados."""

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from villaz_knowledge.chatgpt_importer import import_conversations
from villaz_knowledge.database import initialize_database


def sample(identifier="synthetic-1"):
    return {
        "id": identifier, "conversation_id": identifier, "title": "Exemplo",
        "create_time": 1, "update_time": 2, "current_node": "a",
        "unknown": {"nested": [1, "extra"]},
        "mapping": {
            "root": {"id": "root", "parent": None, "children": ["b", "a"], "message": None},
            "a": {"id": "a", "parent": "root", "children": [], "message": {
                "author": {"role": "user"}, "content": {"content_type": "multimodal_text",
                    "parts": ["Progresso sintético", {"asset_pointer": "synthetic"}, {"text": "segunda parte"}]},
                "metadata": {"unknown": True}}},
            "b": {"id": "b", "parent": "root", "children": [], "message": None},
        },
    }


class TestChatGPTImporter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = sqlite3.connect(":memory:")
        initialize_database(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def write(self, name, records):
        path = Path(self.tmp.name) / name
        path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        return path

    def test_import_preserves_original_branches_and_search(self):
        raw = sample()
        report = import_conversations(self.db, [self.write("conversations-000.json", [raw])])
        self.assertEqual((report.imported, report.skipped, report.conflicts, report.validation_errors), (1, 0, 0, 0))
        self.assertEqual(json.loads(self.db.execute("SELECT raw_json FROM conversations").fetchone()[0]), raw)
        self.assertEqual(self.db.execute("SELECT node_id FROM message_nodes WHERE parent_node_id = 'root' ORDER BY child_order").fetchall(), [("b",), ("a",)])
        self.assertEqual(self.db.execute("SELECT role FROM message_nodes WHERE node_id='b'").fetchone(), (None,))
        self.assertEqual(self.db.execute("SELECT node_id FROM message_search WHERE message_search MATCH 'progresso'").fetchall(), [("a",)])
        self.assertEqual(self.db.execute("SELECT node_id FROM message_search WHERE message_search MATCH 'segunda'").fetchall(), [("a",)])
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_multiple_files_and_idempotence(self):
        files = [self.write("conversations-000.json", [sample()]), self.write("conversations-001.json", [sample("synthetic-2")])]
        self.assertEqual(import_conversations(self.db, files).imported, 2)
        result = import_conversations(self.db, files)
        self.assertEqual((result.imported, result.skipped), (0, 2))
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_nodes").fetchone()[0], 6)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_search").fetchone()[0], 2)

    def test_conflict_does_not_overwrite(self):
        original = sample()
        import_conversations(self.db, [self.write("a.json", [original])])
        changed = copy.deepcopy(original)
        changed["unknown"]["nested"].append("changed")
        result = import_conversations(self.db, [self.write("b.json", [changed])])
        self.assertEqual(result.conflicts, 1)
        self.assertEqual(json.loads(self.db.execute("SELECT raw_json FROM conversations").fetchone()[0]), original)

    def test_invalid_conversations_do_not_leave_partial_data(self):
        invalid = sample("bad")
        invalid["mapping"]["root"]["children"] = ["a", "missing"]
        cycle = sample("cycle")
        cycle["mapping"]["root"]["parent"] = "a"
        cycle["mapping"]["a"]["children"] = ["root"]
        wrong_current = sample("bad-current")
        wrong_current["current_node"] = "missing"
        result = import_conversations(self.db, [self.write("a.json", [invalid, cycle, wrong_current, sample()])])
        self.assertEqual((result.imported, result.validation_errors), (1, 3))
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_nodes").fetchone()[0], 3)

    def test_file_errors_and_unsupported_files(self):
        malformed = Path(self.tmp.name) / "bad.json"
        malformed.write_text("[", encoding="utf-8")
        unsupported = Path(self.tmp.name) / "never-read.dat"
        result = import_conversations(self.db, [malformed, unsupported, self.write("object.json", {})])
        self.assertEqual(result.file_errors, 3)
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)

    def test_outer_transaction_controls_commit(self):
        self.db.execute("BEGIN")
        self.assertEqual(import_conversations(self.db, [self.write("a.json", [sample()])]).imported, 1)
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_search").fetchone()[0], 0)

    def test_database_failure_does_not_leave_partial_conversation(self):
        self.db.execute("""CREATE TRIGGER fail_synthetic BEFORE INSERT ON message_nodes
                           WHEN NEW.node_id = 'b' BEGIN SELECT RAISE(ABORT, 'falha'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            import_conversations(self.db, [self.write("a.json", [sample()])])
        self.assertEqual(self.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_nodes").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_search").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
