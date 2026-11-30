"""Testes do banco de dados VillaZ Knowledge."""

import sqlite3
import unittest

from villaz_knowledge.database import initialize_database


class TestDatabase(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        initialize_database(self.db)

    def tearDown(self):
        self.db.close()

    def test_database_initialization(self):
        """Verifica a criação das tabelas."""

        tabelas = {
            row[0]
            for row in self.db.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type IN ('table', 'view')"
            )
        }

        self.assertIn("conversations", tabelas)
        self.assertIn("message_nodes", tabelas)
        self.assertIn("message_search", tabelas)

    def test_foreign_key_constraint(self):
        """Uma mensagem não pode pertencer a conversa inexistente."""

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                """
                INSERT INTO message_nodes
                    (conversation_id, node_id, role)
                VALUES (?, ?, ?)
                """,
                ("inexistente", "msg-001", "user"),
            )

    def test_search_without_accents(self):
        """Pesquisa deve funcionar sem acentos."""

        self.db.execute(
            """
            INSERT INTO conversations (id, title)
            VALUES (?, ?)
            """,
            ("conv-001", "Tactical RPG"),
        )

        self.db.execute(
            """
            INSERT INTO message_nodes
                (conversation_id, node_id, text_content, role, content_type)
            VALUES (?, ?, ?, 'user', 'text')
            """,
            (
                "conv-001",
                "msg-001",
                "Sistema de progressão de Jobs",
            ),
        )

        resultado = self.db.execute(
            """
            SELECT node_id
            FROM message_search
            WHERE message_search MATCH ?
            """,
            ("progressao",),
        ).fetchone()

        self.assertEqual(resultado, ("msg-001",))

    def test_initialization_is_idempotent(self):
        """Inicializar novamente não deve causar erro."""

        initialize_database(self.db)

        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
