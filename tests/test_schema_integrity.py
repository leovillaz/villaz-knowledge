import sqlite3
import unittest

from contextlib import closing
from unittest.mock import patch

from villaz_knowledge import schema_integrity as si
from villaz_knowledge import schema_versions as sv


class SchemaIntegrityTests(unittest.TestCase):

    def create_database(self, version=6005):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)

        db.execute("PRAGMA foreign_keys=ON")
        db.execute(f"PRAGMA user_version={version}")

        application_id = (
            sv.FINAL_APPLICATION_ID
            if version == sv.FINAL_VERSION
            else sv.CANDIDATE_APPLICATION_ID
        )

        db.execute(
            f"PRAGMA application_id={application_id}"
        )

        return db

    def test_accepts_valid_candidate(self):
        db = self.create_database()

        with patch.object(si, "validate_scope") as scope:
            with patch.object(si, "validate_relations") as relations:
                identity = si.validate_integrity(db)

        self.assertEqual(identity.version, 6005)
        scope.assert_called_once_with(db)
        relations.assert_called_once_with(db)

    def test_final_only_rejects_candidate(self):
        db = self.create_database()

        with self.assertRaises(sv.SchemaVersionError):
            si.validate_integrity(db, final_only=True)

    def test_accepts_final_identity(self):
        db = self.create_database(version=6)

        with patch.object(si, "validate_scope"):
            with patch.object(si, "validate_relations"):
                result = si.validate_integrity(
                    db, final_only=True
                )

        self.assertEqual(result.version, 6)

    def test_rejects_disabled_foreign_keys(self):
        db = self.create_database()
        db.execute("PRAGMA foreign_keys=OFF")

        with self.assertRaisesRegex(
            si.SchemaIntegrityError,
            "foreign_keys_disabled",
        ):
            si.validate_integrity(db)

    def test_rejects_previous_candidate(self):
        db = self.create_database(version=6004)

        with self.assertRaises(si.SchemaIntegrityError):
            si.validate_integrity(db)

    def test_detects_broken_foreign_keys(self):
        db = self.create_database()

        db.execute("PRAGMA foreign_keys=OFF")

        db.execute(
            "CREATE TABLE parent(id INTEGER PRIMARY KEY)"
        )

        db.execute("""
            CREATE TABLE child(
                id INTEGER PRIMARY KEY,
                parent_id INTEGER REFERENCES parent(id)
            )
        """)

        db.execute("INSERT INTO child VALUES (1, 99)")
        db.commit()

        db.execute("PRAGMA foreign_keys=ON")

        with self.assertRaisesRegex(
            si.SchemaIntegrityError,
            "foreign_key_check_failed",
        ):
            si.validate_integrity(db)

    def test_relation_validator_rejects_violation(self):
        db = self.create_database()

        with patch.dict(
            si.CHECKS,
            {"synthetic_violation": "SELECT 1"},
            clear=True,
        ):
            with self.assertRaisesRegex(
                si.SchemaIntegrityError,
                "synthetic_violation",
            ):
                si.validate_relations(db)

    def test_relation_validator_accepts_empty_results(self):
        db = self.create_database()

        with patch.dict(
            si.CHECKS,
            {"synthetic_valid": "SELECT 1 WHERE 0"},
            clear=True,
        ):
            si.validate_relations(db)

    def test_missing_administrator(self):
        db = self.create_database()

        db.executescript("""
            CREATE TABLE principals(
                id TEXT,
                global_role TEXT,
                status TEXT,
                kind TEXT
            );

            CREATE TABLE users(principal_id TEXT);
            CREATE TABLE credentials(principal_id TEXT);
        """)

        query = si.CHECKS["missing_active_administrator"]

        self.assertIsNotNone(db.execute(query).fetchone())

        db.executescript("""
            INSERT INTO principals
            VALUES ('synthetic', 'administrator',
                    'active', 'human');

            INSERT INTO users VALUES ('synthetic');
            INSERT INTO credentials VALUES ('synthetic');
        """)

        self.assertIsNone(db.execute(query).fetchone())

        db.execute("UPDATE principals SET status='disabled'")

        self.assertIsNotNone(db.execute(query).fetchone())

    def test_detects_revision_gap(self):
        db = self.create_database()

        db.executescript("""
            CREATE TABLE documents(id TEXT, revision INTEGER);

            CREATE TABLE document_revisions(
                document_id TEXT,
                revision INTEGER
            );

            INSERT INTO documents VALUES ('synthetic', 3);

            INSERT INTO document_revisions
            VALUES ('synthetic', 1), ('synthetic', 3);
        """)

        query = si.CHECKS["invalid_revision_sequence"]

        self.assertIsNotNone(db.execute(query).fetchone())

        db.execute("""
            INSERT INTO document_revisions
            VALUES ('synthetic', 2)
        """)

        self.assertIsNone(db.execute(query).fetchone())
