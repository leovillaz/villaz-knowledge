"""Testes de sincronizacao automatica do FTS5."""

import sqlite3
import unittest

from villaz_knowledge.database import initialize_database


class TestFTSSync(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        initialize_database(self.db)

        self.db.execute(
            "INSERT INTO conversations (id, title) VALUES (?, ?)",
            ("conv-001", "Conversa de teste"),
        )

    def tearDown(self):
        self.db.close()

    def inserir(self, node_id, texto, tipo="text", role="user"):
        self.db.execute(
            """
            INSERT INTO message_nodes
                (conversation_id, node_id, role,
                 content_type, text_content)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("conv-001", node_id, role, tipo, texto),
        )

    def pesquisar(self, termo):
        return self.db.execute(
            """
            SELECT node_id FROM message_search
            WHERE message_search MATCH ?
            """,
            (termo,),
        ).fetchall()

    def test_insert_automatico(self):
        self.inserir("msg-001", "Progressão de Jobs")
        self.assertEqual(
            self.pesquisar("progressao"),
            [("msg-001",)],
        )

    def test_update_automatico(self):
        self.inserir("msg-001", "Progressão de Jobs")

        self.db.execute(
            """
            UPDATE message_nodes SET text_content = ?
            WHERE conversation_id = ? AND node_id = ?
            """,
            ("Sistema de habilidades", "conv-001", "msg-001"),
        )

        self.assertEqual(self.pesquisar("progressao"), [])
        self.assertEqual(
            self.pesquisar("habilidades"),
            [("msg-001",)],
        )

    def test_delete_automatico(self):
        self.inserir("msg-001", "Progressão de Jobs")

        self.db.execute(
            """
            DELETE FROM message_nodes
            WHERE conversation_id = ? AND node_id = ?
            """,
            ("conv-001", "msg-001"),
        )

        self.assertEqual(self.pesquisar("progressao"), [])

    def test_excluir_conversa_remove_indice(self):
        self.inserir("msg-001", "Progressão de Jobs")

        self.db.execute(
            "DELETE FROM conversations WHERE id = ?",
            ("conv-001",),
        )

        self.assertEqual(self.pesquisar("progressao"), [])

    def test_conteudo_tecnico_nao_indexado(self):
        self.inserir(
            "msg-001", "Termoexclusivoalpha",
            tipo="thoughts", role="assistant",
        )
        self.inserir(
            "msg-002", "Termoexclusivobeta",
            tipo="reasoning_recap", role="assistant",
        )

        self.assertEqual(
            self.pesquisar("Termoexclusivoalpha"), []
        )
        self.assertEqual(
            self.pesquisar("Termoexclusivobeta"), []
        )

    def test_update_nao_duplica_indice(self):
        self.inserir("msg-001", "Progressão de Jobs")

        for _ in range(3):
            self.db.execute(
                """
                UPDATE message_nodes SET text_content = ?
                WHERE conversation_id = ? AND node_id = ?
                """,
                ("Progressão de Jobs", "conv-001", "msg-001"),
            )

        self.assertEqual(
            self.pesquisar("progressao"),
            [("msg-001",)],
        )


if __name__ == "__main__":
    unittest.main()
