"""Migracao v5 -> v6 usando somente dados sinteticos."""

import hashlib
import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge import (
    auth,
    core,
    migrate_v6,
    schema_versions as sv,
    schema_integrity,
)

from villaz_knowledge.database import (
    initialize_database,
)

from villaz_knowledge.identity_candidate import (
    candidate_database,
)


PASSWORD = "Synthetic-Legacy-Password-2026"


class MigrationV6Tests(unittest.TestCase):

    def setUp(self):

        temp = tempfile.TemporaryDirectory(
            prefix="villaz-migrate-v6-"
        )

        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.knowledge = (
            self.root / "legacy-v5.sqlite3"
        )

        self.auth = (
            self.root / "legacy-auth.sqlite3"
        )

        self.destination = (
            self.root / "migrated-v6.sqlite3"
        )

        with closing(
            sqlite3.connect(self.knowledge)
        ) as db:

            initialize_database(db)
            db.execute("PRAGMA foreign_keys=ON")

            fallback = db.execute("""
                SELECT id FROM workspaces
                ORDER BY id LIMIT 1
            """).fetchone()

            self.workspace = (
                fallback[0] if fallback
                else core.create_workspace(
                    db, "Synthetic Workspace"
                )
            )

            page = core.create_page(
                db,
                self.workspace,
                "Synthetic Page",
                "Synthetic migration content",
            )

            self.page = page["document_id"]

            db.commit()

        auth.provision(self.auth, PASSWORD)

    def migrate(self, **overrides):
        options = {
            "username": "legacy-admin",
            "display_name": "Legacy Administrator",
            "fallback_workspace_id": self.workspace,
            "sources_offline": True,
        }

        options.update(overrides)

        return migrate_v6.migrate_copy(
            self.knowledge,
            self.auth,
            self.destination,
            **options,
        )

    def source_hashes(self):
        return tuple(
            hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in (self.knowledge, self.auth)
        )

    def test_complete_migration(self):

        before = self.source_hashes()

        report = self.migrate()

        self.assertEqual(
            report["schema_version"], 6
        )

        self.assertEqual(report["documents"], 1)

        self.assertEqual(
            self.source_hashes(), before
        )

        with candidate_database(
            self.destination,
            version=sv.FINAL_VERSION,
        ) as db:

            schema_integrity.validate_integrity(
                db, final_only=True
            )

            self.assertEqual(
                db.execute("""
                    SELECT content FROM documents
                    WHERE id=?
                """, (self.page,)).fetchone()[0],
                "Synthetic migration content",
            )

    def test_preserves_administrator_password(self):
        self.migrate()

        with candidate_database(
            self.destination,
            version=sv.FINAL_VERSION,
        ) as db:

            username, password_hash = db.execute("""
                SELECT u.username, c.password_hash
                FROM users u
                JOIN credentials c
                  ON c.principal_id=u.principal_id
            """).fetchone()

            self.assertEqual(
                username, "legacy-admin"
            )

            self.assertTrue(
                auth.PASSWORD_HASHER.verify(
                    password_hash, PASSWORD
                )
            )

    def test_does_not_import_legacy_sessions(self):

        with closing(
            sqlite3.connect(self.auth)
        ) as db:

            with db:
                db.execute("""
                    INSERT INTO sessions
                    VALUES (?, ?, ?)
                """, (
                    b"synthetic-token-hash",
                    2000000000,
                    2000000000,
                ))

        self.migrate()

        with candidate_database(
            self.destination,
            version=sv.FINAL_VERSION,
        ) as db:

            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM sessions"
                ).fetchone()[0],
                0,
            )

    def test_requires_offline_confirmation(self):

        with self.assertRaises(
            migrate_v6.MigrationError
        ):
            self.migrate(sources_offline=False)

        self.assertFalse(
            self.destination.exists()
        )

    def test_existing_destination_is_preserved(self):

        self.destination.write_bytes(
            b"existing-destination"
        )

        with self.assertRaises(FileExistsError):
            self.migrate()

        self.assertEqual(
            self.destination.read_bytes(),
            b"existing-destination",
        )

    def test_invalid_fallback_aborts(self):

        before = self.source_hashes()

        with self.assertRaises(
            migrate_v6.MigrationError
        ):
            self.migrate(
                fallback_workspace_id="missing"
            )

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            self.source_hashes(), before
        )

    def test_failed_promotion_does_not_publish(self):

        before = self.source_hashes()

        with patch.object(
            migrate_v6.schema_v6,
            "promote_candidate",
            side_effect=RuntimeError(
                "synthetic-failure"
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "synthetic-failure",
            ):
                self.migrate()

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            self.source_hashes(), before
        )

        self.assertEqual(
            list(self.root.glob(".migration-v6-*")),
            [],
        )

    def test_inventory_mismatch_aborts(self):

        original = migrate_v6._inventory

        calls = 0

        def mismatched_inventory(db, projections):
            nonlocal calls

            result = original(db, projections)
            calls += 1

            if calls == 2:
                result["documents"] = (
                    999, "synthetic-mismatch"
                )

            return result

        with patch.object(
            migrate_v6,
            "_inventory",
            side_effect=mismatched_inventory,
        ):
            with self.assertRaisesRegex(
                migrate_v6.MigrationError,
                "Inventario legado divergente",
            ):
                self.migrate()

        self.assertFalse(
            self.destination.exists()
        )
