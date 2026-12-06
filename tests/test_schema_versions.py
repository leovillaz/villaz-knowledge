import sqlite3
import unittest

from contextlib import closing

from villaz_knowledge import schema_versions as sv
from villaz_knowledge.database import SCHEMA_VERSION


class SchemaVersionTests(unittest.TestCase):

    def test_legacy_version_is_preserved(self):
        self.assertEqual(SCHEMA_VERSION, 5)

    def test_candidate_versions(self):
        for version in (6002, 6003, 6004, 6005):
            with self.subTest(version=version):
                identity = sv.SchemaIdentity(
                    version,
                    sv.CANDIDATE_APPLICATION_ID,
                )

                self.assertEqual(
                    sv.classify(identity),
                    "candidate",
                )

    def test_final_version(self):
        identity = sv.SchemaIdentity(
            6, sv.FINAL_APPLICATION_ID
        )

        self.assertEqual(
            sv.classify(identity), "final"
        )

        self.assertTrue(sv.supports_scope(identity))
        self.assertTrue(
            sv.supports_lifecycle(identity)
        )

    def test_lifecycle_is_not_numeric(self):
        for version in (6002, 6003, 6004, 6005):
            identity = sv.SchemaIdentity(
                version,
                sv.CANDIDATE_APPLICATION_ID,
            )

            self.assertEqual(
                sv.supports_lifecycle(identity),
                version == 6005,
            )

    def test_scope_capabilities(self):
        for version in (6002, 6003, 6004, 6005):
            identity = sv.SchemaIdentity(
                version,
                sv.CANDIDATE_APPLICATION_ID,
            )

            self.assertEqual(
                sv.supports_scope(identity),
                version in (6004, 6005),
            )

    def test_rejects_mismatched_application_id(self):
        identities = (
            sv.SchemaIdentity(
                6, sv.CANDIDATE_APPLICATION_ID
            ),
            sv.SchemaIdentity(
                6005, sv.FINAL_APPLICATION_ID
            ),
            sv.SchemaIdentity(
                5, sv.FINAL_APPLICATION_ID
            ),
            sv.SchemaIdentity(6, 0),
            sv.SchemaIdentity(
                9999, sv.CANDIDATE_APPLICATION_ID
            ),
        )

        for identity in identities:
            with self.subTest(identity=identity):
                with self.assertRaises(
                    sv.SchemaVersionError
                ):
                    sv.classify(identity)

    def test_read_sqlite_identity(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("PRAGMA user_version=6")

            db.execute(
                f"PRAGMA application_id="
                f"{sv.FINAL_APPLICATION_ID}"
            )

            identity = sv.read_identity(db)

            self.assertEqual(identity.version, 6)
            self.assertEqual(
                identity.application_id,
                sv.FINAL_APPLICATION_ID,
            )

            self.assertEqual(
                sv.require_final(db), identity
            )

    def test_final_guard_rejects_candidate(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("PRAGMA user_version=6005")

            db.execute(
                f"PRAGMA application_id="
                f"{sv.CANDIDATE_APPLICATION_ID}"
            )

            with self.assertRaises(
                sv.SchemaVersionError
            ):
                sv.require_final(db)
