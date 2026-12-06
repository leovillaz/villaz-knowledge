"""Regressao integrada do lifecycle sobre schema v6."""

import sqlite3

import test_lifecycle_v2 as lifecycle_tests

from contextlib import closing

from villaz_knowledge import schema_v6
from villaz_knowledge import schema_versions as sv
from villaz_knowledge import schema_integrity

from villaz_knowledge.api.knowledge_v2 import (
    open_scope_database,
)


class FinalLifecycleTests(
    lifecycle_tests.LifecycleApiTests
):

    def setUp(self):
        super().setUp()

        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA foreign_keys=ON")

            db.create_function(
                "villaz_purge_target", 1,
                lambda identifier: 0,
            )

            schema_v6.promote_candidate(db)

        with open_scope_database(self.path) as db:
            self.assertEqual(
                sv.read_identity(db).version,
                sv.FINAL_VERSION,
            )

            schema_integrity.validate_integrity(
                db, final_only=True
            )

    def test_final_connection_identity(self):
        with open_scope_database(self.path) as db:
            identity = sv.require_final(db)

            self.assertEqual(
                identity.application_id,
                sv.FINAL_APPLICATION_ID,
            )

    def test_final_purge_function_registered(self):
        with open_scope_database(self.path) as db:
            self.assertEqual(
                db.execute(
                    "SELECT villaz_purge_target(?)",
                    ("synthetic",),
                ).fetchone()[0],
                0,
            )

    def test_final_foreign_keys_enabled(self):
        with open_scope_database(self.path) as db:
            self.assertEqual(
                db.execute(
                    "PRAGMA foreign_keys"
                ).fetchone()[0],
                1,
            )
