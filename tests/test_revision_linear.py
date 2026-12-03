"""Regressao do versionamento linear no schema v5."""

import sqlite3
import unittest

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from villaz_knowledge import core, knowledge, domain_database
from villaz_knowledge.database import initialize_database
from villaz_knowledge.revision_schema import migrate_v4_to_v5


class LinearRevisionTests(unittest.TestCase):

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        self.path = Path(folder.name) / "synthetic.sqlite3"

        with closing(sqlite3.connect(self.path)) as db:
            initialize_database(db)

        # Somente o teste utiliza v5 nesta etapa.
        with patch.object(domain_database, "SCHEMA_VERSION", 5):
            self.db = domain_database.open_domain_database(self.path)

        self.addCleanup(self.db.close)

        self.workspace = core.list_workspaces(self.db)[0][0]

        self.page = core.create_page(
            self.db, self.workspace, "Teste", "marcador1"
        )["document_id"]

        for number in range(2, 6):
            self.edit(f"marcador{number}")

    def current(self):
        return knowledge.get_document(self.db, self.page)

    def history(self):
        return knowledge.document_history(self.db, self.page)

    def numbers(self):
        return [item["revision"] for item in self.history()]

    def edit(self, content):
        current = self.current()

        return knowledge.update_document(
            self.db, self.page, current["revision"],
            title=current["title"],
            content=content,
            expected_generation=current["generation"],
        )

    def restore(self, revision):
        current = self.current()

        return knowledge.restore_revision(
            self.db, self.page, current["revision"], revision,
            expected_generation=current["generation"],
        )

    def test_truncates_and_reuses_visible_numbers(self):
        restored = self.restore(3)

        self.assertEqual(restored["revision"], 3)
        self.assertEqual(restored["content"], "marcador3")
        self.assertEqual(restored["generation"], 6)
        self.assertEqual(self.numbers(), [1, 2, 3])

        saved = self.edit("novo marcador4")

        self.assertEqual(saved["revision"], 4)
        self.assertEqual(saved["generation"], 7)
        self.assertEqual(self.numbers(), [1, 2, 3, 4])

        page = core.get_page(self.db, self.page)
        self.assertEqual(page["generation"], 7)

    def test_rejects_aba_conflict(self):
        stale = self.current()

        self.restore(3)
        self.edit("nova quatro")
        self.edit("nova cinco")

        current = self.current()

        self.assertEqual(current["revision"], stale["revision"])
        self.assertNotEqual(
            current["generation"], stale["generation"]
        )

        with self.assertRaises(knowledge.RevisionConflict):
            knowledge.update_document(
                self.db, self.page, stale["revision"],
                title="Obsoleto",
                content="Nao sobrescrever",
                expected_generation=stale["generation"],
            )

        self.assertEqual(self.current(), current)

    def test_missing_generation_is_rejected(self):
        current = self.current()

        with self.assertRaises(knowledge.RevisionConflict):
            knowledge.update_document(
                self.db, self.page, current["revision"],
                title="Teste",
                content="Alteracao sem geracao",
            )

        with self.assertRaises(knowledge.RevisionConflict):
            knowledge.restore_revision(
                self.db, self.page, current["revision"], 3
            )

        self.assertEqual(self.numbers(), [1, 2, 3, 4, 5])

    def test_noop_preserves_generation(self):
        before = self.current()

        self.assertEqual(self.restore(5), before)
        self.assertEqual(self.edit(before["content"]), before)
        self.assertEqual(self.current(), before)

    def test_restore_identical_content_still_truncates(self):
        self.edit("marcador3")

        restored = self.restore(3)

        self.assertEqual(restored["content"], "marcador3")
        self.assertEqual(restored["revision"], 3)
        self.assertEqual(self.numbers(), [1, 2, 3])

    def test_invalid_target_preserves_history(self):
        before = self.current()

        with self.assertRaises(LookupError):
            self.restore(99)

        with self.assertRaises(knowledge.RevisionConflict):
            knowledge.restore_revision(
                self.db, self.page, before["revision"], 3,
                expected_generation=before["generation"],
                expected_target_created_at="obsoleto",
            )

        self.assertEqual(self.current(), before)
        self.assertEqual(self.numbers(), [1, 2, 3, 4, 5])

    def test_truncation_does_not_affect_other_pages(self):
        other = core.create_page(
            self.db, self.workspace, "Outra", "Preservar"
        )

        identifier = other["document_id"]

        core.link_reference(self.db, self.page, identifier)

        tag = core.create_tag(self.db, self.workspace, "Teste")
        core.link_tag(self.db, self.page, tag)

        self.restore(3)

        self.assertEqual(
            core.references(self.db, self.page),
            [(identifier, "Outra")]
        )

        self.assertEqual(
            core.list_tags(self.db, self.workspace, self.page),
            [(tag, "Teste")]
        )

        self.assertEqual(
            len(knowledge.document_history(self.db, identifier)), 1
        )

    def test_trash_and_recovery_preserve_existing_history(self):
        current = self.current()

        trashed = knowledge.set_document_status(
            self.db, self.page, current["revision"], "trashed",
            expected_generation=current["generation"],
        )

        self.assertEqual(trashed["revision"], 6)

        with self.assertRaises(knowledge.RevisionConflict):
            core.restore_page(
                self.db, self.page, 6,
                expected_generation=current["generation"],
            )

        recovered = core.restore_page(
            self.db, self.page, 6,
            expected_generation=trashed["generation"],
        )

        self.assertEqual(recovered["status"], "active")
        self.assertEqual(recovered["content"], "marcador5")
        self.assertEqual(recovered["revision"], 7)
        self.assertEqual(self.numbers(), list(range(1, 8)))

    def test_authorizer_protects_history_and_generation(self):
        statements = [
            (
                "UPDATE document_generations SET generation=1 "
                "WHERE document_id=?", (self.page,)
            ),
            (
                "DELETE FROM document_generations "
                "WHERE document_id=?", (self.page,)
            ),
            (
                "DELETE FROM document_revisions "
                "WHERE document_id=? AND revision=5", (self.page,)
            ),
            (
                "UPDATE document_revisions SET content='Invalido' "
                "WHERE document_id=?", (self.page,)
            ),
        ]

        for sql, params in statements:
            with self.subTest(sql=sql):
                with self.assertRaises(sqlite3.DatabaseError):
                    self.db.execute(sql, params)

                self.db.rollback()

        self.assertEqual(self.numbers(), [1, 2, 3, 4, 5])

    def test_fts_matches_restored_content(self):
        self.restore(3)

        with closing(sqlite3.connect(self.path)) as reader:
            row = reader.execute("""
                SELECT content FROM pages_search
                WHERE document_id=?
            """, (self.page,)).fetchone()

            self.assertEqual(row, ("marcador3",))

            matches = reader.execute("""
                SELECT document_id FROM pages_search
                WHERE pages_search MATCH 'marcador5'
            """).fetchall()

            self.assertEqual(matches, [])

            self.assertEqual(
                reader.execute("PRAGMA integrity_check").fetchall(),
                [("ok",)]
            )

            self.assertEqual(
                reader.execute("PRAGMA foreign_key_check").fetchall(),
                []
            )


if __name__ == "__main__":
    unittest.main()
