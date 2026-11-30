"""Testes de persistencia do SQLite."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from villaz_knowledge.storage import open_database


class TestStorage(unittest.TestCase):

    def setUp(self):
        self.tempdir = TemporaryDirectory()
        self.db_path = (
            Path(self.tempdir.name) / "dados" / "knowledge.sqlite3"
        )

    def tearDown(self):
        self.tempdir.cleanup()

    def test_persistencia_apos_reabrir(self):
        with closing(open_database(self.db_path)) as db:
            with db:
                db.execute(
                    "INSERT INTO conversations (id, title) VALUES (?, ?)",
                    ("conv-001", "Tactical RPG"),
                )
                db.execute(
                    """
                    INSERT INTO message_nodes
                    (conversation_id, node_id, role,
                     content_type, text_content)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        "conv-001", "msg-001", "user",
                        "text", "Progressão de Jobs",
                    ),
                )

        with closing(open_database(self.db_path)) as db:
            resultado = db.execute(
                """
                SELECT node_id FROM message_search
                WHERE message_search MATCH ?
                """,
                ("progressao",),
            ).fetchone()

            self.assertEqual(resultado, ("msg-001",))

            integridade = db.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

            self.assertEqual(integridade, "ok")

    def test_rollback(self):
        with closing(open_database(self.db_path)) as db:
            with self.assertRaises(RuntimeError):
                with db:
                    db.execute(
                        """
                        INSERT INTO conversations (id, title)
                        VALUES (?, ?)
                        """,
                        ("conv-rollback", "Teste"),
                    )
                    raise RuntimeError("Falha simulada")

        with closing(open_database(self.db_path)) as db:
            resultado = db.execute(
                "SELECT COUNT(*) FROM conversations"
            ).fetchone()[0]

            self.assertEqual(resultado, 0)

    def test_foreign_keys_apos_reabrir(self):
        with closing(open_database(self.db_path)):
            pass

        with closing(open_database(self.db_path)) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    """
                    INSERT INTO message_nodes
                    (conversation_id, node_id, role)
                    VALUES (?, ?, ?)
                    """,
                    ("inexistente", "msg-001", "user"),
                )


if __name__ == "__main__":
    unittest.main()
