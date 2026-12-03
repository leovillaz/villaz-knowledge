"""Testes sinteticos da migracao por copia."""

import sqlite3
import unittest

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from villaz_knowledge import core, knowledge
from villaz_knowledge.core_schema import migrate_v3_to_v4
from villaz_knowledge.migrate_v5 import migrate_copy, inventory


class MigrationCopyTests(unittest.TestCase):

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.source = self.root / "v4.sqlite3"
        self.target = self.root / "v5.sqlite3"

        fixture = (
            Path(__file__).parent
            / "fixtures"
            / "schema_v3.sql"
        )

        self.db = sqlite3.connect(self.source)
        self.addCleanup(self.db.close)

        self.db.executescript(
            fixture.read_text(encoding="utf-8")
        )

        self.db.execute("PRAGMA foreign_keys=ON")
        migrate_v3_to_v4(self.db)

        self.db.execute("PRAGMA journal_mode=WAL")

        workspace = core.list_workspaces(self.db)[0][0]

        page = core.create_page(
            self.db, workspace,
            "Pagina sintetica", "Original"
        )

        self.identifier = page["document_id"]

        knowledge.update_document(
            self.db, self.identifier, 1,
            title="Pagina sintetica",
            content="Conteudo atualizado"
        )

        self.db.commit()

    def test_preserves_data_and_source(self):
        before = inventory(self.db)

        result = migrate_copy(
            self.source, self.target
        )

        self.assertEqual(result["schema_version"], 5)
        self.assertEqual(result["documents"], 1)
        self.assertEqual(result["revisions"], 2)

        self.assertEqual(
            self.db.execute(
                "PRAGMA user_version"
            ).fetchone()[0], 4
        )

        self.assertEqual(inventory(self.db), before)

        with closing(sqlite3.connect(self.target)) as db:
            self.assertEqual(inventory(db), before)

            self.assertEqual(
                db.execute(
                    "PRAGMA user_version"
                ).fetchone()[0], 5
            )

            doc = knowledge.get_document(
                db, self.identifier
            )

            self.assertEqual(doc["revision"], 2)
            self.assertEqual(doc["generation"], 1)

            self.assertEqual(
                doc["content"],
                "Conteudo atualizado"
            )

        self.assertEqual(
            self.target.stat().st_mode & 0o777,
            0o600
        )

    def test_existing_destination_is_preserved(self):
        self.target.write_bytes(b"preservar")

        with self.assertRaises(FileExistsError):
            migrate_copy(self.source, self.target)

        self.assertEqual(
            self.target.read_bytes(),
            b"preservar"
        )

    def test_failure_does_not_publish_destination(self):
        before = inventory(self.db)

        with patch(
            "villaz_knowledge.migrate_v5.migrate_v4_to_v5",
            side_effect=RuntimeError("Falha sintetica")
        ):
            with self.assertRaises(RuntimeError):
                migrate_copy(self.source, self.target)

        self.assertFalse(self.target.exists())
        self.assertEqual(inventory(self.db), before)

        self.assertEqual(
            list(self.root.glob(".migration-v5-*")),
            []
        )

    def test_incompatible_source_is_rejected(self):
        self.db.execute("PRAGMA user_version=3")
        self.db.commit()

        with self.assertRaises(ValueError):
            migrate_copy(self.source, self.target)

        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
