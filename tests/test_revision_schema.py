"""Testes sinteticos da migracao e do truncamento de revisoes."""

import sqlite3
import unittest

from pathlib import Path
from villaz_knowledge.core_schema import migrate_v3_to_v4
from villaz_knowledge import knowledge
from villaz_knowledge.revision_schema import migrate_v4_to_v5


class RevisionSchemaTests(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        fixture = Path(__file__).parent / "fixtures" / "schema_v3.sql"
        self.db.executescript(fixture.read_text(encoding="utf-8"))
        migrate_v3_to_v4(self.db)

        self.identifier = knowledge.create_document(
            self.db, "Teste", "Conteudo original"
        )["id"]

        self.other = knowledge.create_document(
            self.db, "Outra pagina", "Preservar"
        )["id"]

        for revision in range(2, 6):
            knowledge.update_document(
                self.db,
                self.identifier,
                revision - 1,
                title="Teste",
                content=f"Conteudo {revision}",
            )

    def history(self):
        return [
            row["revision"]
            for row in knowledge.document_history(
                self.db, self.identifier
            )
        ]

    def generation(self):
        return self.db.execute("""
            SELECT generation FROM document_generations
            WHERE document_id=?
        """, (self.identifier,)).fetchone()[0]

    def restore_three(self):
        self.db.execute("""
            UPDATE documents
            SET revision=3, content='Conteudo 3'
            WHERE id=?
        """, (self.identifier,))

    def test_migration_preserves_history(self):
        before = self.db.execute(
            "SELECT * FROM document_revisions"
            " ORDER BY document_id, revision"
        ).fetchall()

        migrate_v4_to_v5(self.db)

        self.assertEqual(
            self.db.execute(
                "PRAGMA user_version"
            ).fetchone()[0], 5
        )

        self.assertEqual(
            self.db.execute(
                "SELECT * FROM document_revisions"
                " ORDER BY document_id, revision"
            ).fetchall(), before
        )

        self.assertEqual(self.generation(), 1)
        self.assertEqual(self.history(), [1, 2, 3, 4, 5])

    def test_restore_truncates_history(self):
        migrate_v4_to_v5(self.db)

        with self.db:
            self.restore_three()

        self.assertEqual(self.history(), [1, 2, 3])
        self.assertEqual(self.generation(), 2)

        updated = knowledge.update_document(
            self.db,
            self.identifier,
            3,
            title="Teste",
            content="Nova revisao quatro",
            expected_generation=2,
        )

        self.assertEqual(updated["revision"], 4)
        self.assertEqual(self.history(), [1, 2, 3, 4])
        self.assertEqual(self.generation(), 3)

        self.assertEqual(
            len(knowledge.document_history(
                self.db, self.other
            )), 1
        )

        self.assertEqual(
            self.db.execute(
                "PRAGMA foreign_key_check"
            ).fetchall(), []
        )

    def test_rollback_preserves_everything(self):
        migrate_v4_to_v5(self.db)

        self.db.execute("BEGIN")
        self.restore_three()

        self.assertEqual(self.history(), [1, 2, 3])

        self.db.rollback()

        self.assertEqual(self.history(), [1, 2, 3, 4, 5])
        self.assertEqual(self.generation(), 1)

        current = knowledge.get_document(
            self.db, self.identifier
        )

        self.assertEqual(current["revision"], 5)
        self.assertEqual(current["content"], "Conteudo 5")

    def test_remaining_history_is_protected(self):
        migrate_v4_to_v5(self.db)

        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute("""
                    DELETE FROM document_revisions
                    WHERE document_id=? AND revision=2
                """, (self.identifier,))

        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute("""
                    UPDATE document_revisions
                    SET content='Alteracao indevida'
                    WHERE document_id=?
                """, (self.identifier,))

        self.assertEqual(self.history(), [1, 2, 3, 4, 5])

    def test_invalid_restore_is_rejected(self):
        migrate_v4_to_v5(self.db)

        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute("""
                    UPDATE documents
                    SET revision=3, content='Invalido'
                    WHERE id=?
                """, (self.identifier,))

        self.assertEqual(self.history(), [1, 2, 3, 4, 5])
        self.assertEqual(self.generation(), 1)

    def test_noop_does_not_change_generation(self):
        migrate_v4_to_v5(self.db)

        with self.db:
            self.db.execute("""
                UPDATE documents SET content=content
                WHERE id=?
            """, (self.identifier,))

        self.assertEqual(self.generation(), 1)

    def test_new_document_gets_generation(self):
        migrate_v4_to_v5(self.db)

        doc = knowledge.create_document(
            self.db, "Novo", "Teste"
        )

        self.assertEqual(
            self.db.execute("""
                SELECT generation
                FROM document_generations
                WHERE document_id=?
            """, (doc["id"],)).fetchone()[0], 1
        )


if __name__ == "__main__":
    unittest.main()
