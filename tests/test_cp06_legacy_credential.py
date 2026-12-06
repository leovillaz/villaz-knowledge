"""Legacy credential rehash on successful login, not on denial."""
import sqlite3
import unittest
from contextlib import closing
from argon2 import PasswordHasher, Type
import test_migrate_v6 as migration
from villaz_knowledge import auth_sessions as auth, migrate_v6
from villaz_knowledge.legacy_credential import validate_import_hash
from villaz_knowledge.api.knowledge_v2 import open_scope_database
from villaz_knowledge.audit_context import request_correlation


class LegacyCredentialTests(unittest.TestCase):
    setUp = migration.MigrationV6Tests.setUp
    migrate = migration.MigrationV6Tests.migrate
    source_hashes = migration.MigrationV6Tests.source_hashes

    def replace_source(self, hash_value):
        with closing(sqlite3.connect(self.auth)) as db, db:
            db.execute("UPDATE administrator SET password_hash=? WHERE id=1", (hash_value,))

    def test_legacy_password_rehashed_only_after_success(self):
        old = PasswordHasher(type=Type.ID, time_cost=1, memory_cost=8192, parallelism=1).hash(migration.PASSWORD)
        self.replace_source(old)
        before = self.source_hashes()
        self.migrate()
        self.assertEqual(self.source_hashes(), before)
        with open_scope_database(self.destination) as db:
            self.assertEqual(db.execute("SELECT password_hash,credential_version FROM credentials").fetchone(), (old, 1))
            with self.assertRaises(auth.AuthenticationDenied):
                auth.login(db, "legacy-admin", "wrong synthetic password", origin="127.0.0.1")
            self.assertEqual(db.execute("SELECT password_hash,credential_version FROM credentials").fetchone(), (old, 1))
            ctx = request_correlation.set("synthetic-rehash-correlation")
            try:
                result = auth.login(db, "legacy-admin", migration.PASSWORD, origin="127.0.0.1")
            finally:
                request_correlation.reset(ctx)
            stored, version = db.execute("SELECT password_hash,credential_version FROM credentials").fetchone()
            self.assertEqual(version, 2)
            self.assertFalse(auth.PASSWORD_HASHER.check_needs_rehash(stored))
            self.assertTrue(auth.PASSWORD_HASHER.verify(stored, migration.PASSWORD))
            with auth._transaction(db):
                self.assertEqual(auth.require_session(db, result.token).principal_id, result.session.principal_id)
            self.assertEqual({r[0] for r in db.execute("SELECT action FROM audit_events WHERE correlation_id=?", ("synthetic-rehash-correlation",))}, {"CREDENTIAL_REHASHED", "LOGIN"})
            auth.login(db, "legacy-admin", migration.PASSWORD, origin="127.0.0.1")
            self.assertEqual(db.execute("SELECT credential_version FROM credentials").fetchone()[0], 2)

    def test_rejects_non_argon2id_or_out_of_budget_without_publication(self):
        old = PasswordHasher(type=Type.I, time_cost=1, memory_cost=8192, parallelism=1).hash(migration.PASSWORD)
        for invalid in (old, "$argon2id$v=19$m=999999,t=1,p=1$YWJjZGVmZ2g$YWJjZGVmZ2hpamtsbW5vcA", "invalid"):
            with self.subTest():
                with self.assertRaises(ValueError):
                    validate_import_hash(invalid)
                self.replace_source(invalid)
                with self.assertRaises(migrate_v6.MigrationError):
                    self.migrate()
                self.assertFalse(self.destination.exists())
