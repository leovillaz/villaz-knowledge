"""Explicit cutoff, no mutation of the original or automatic deletion."""
import os
import unittest
from unittest.mock import patch
import test_migrate_v6 as migration
from villaz_knowledge import audit_retention as retention, backup_v6 as bv, auth_sessions as auth
from villaz_knowledge.api.knowledge_v2 import open_scope_database


class AuditRetentionTests(unittest.TestCase):
    setUp = migration.MigrationV6Tests.setUp
    migrate = migration.MigrationV6Tests.migrate

    def fixture(self):
        self.migrate()
        with open_scope_database(self.destination) as db, auth._transaction(db):
            with patch.object(auth, '_now', return_value=100):
                auth._audit(db, 'OLD_SYNTHETIC', 'denied')
            with patch.object(auth, '_now', return_value=200):
                auth._audit(db, 'KEEP_SYNTHETIC', 'denied')

    def run_retention(self, **kwargs):
        options = dict(before=150, confirm_isolated=True)
        options.update(kwargs)
        return retention.retention_copy(self.root, self.destination.name, **options)

    def test_preview_and_new_copy_preserve_source(self):
        self.fixture()
        before = self.destination.read_bytes()
        preview = self.run_retention()
        self.assertFalse(preview['published'])
        self.assertEqual(preview['events_eligible'], 1)
        report = self.run_retention(destination_name='retained.sqlite3')
        self.assertEqual(report['events_removed'], 1)
        self.assertEqual(self.destination.read_bytes(), before)
        with open_scope_database(self.root/'retained.sqlite3') as db:
            actions = {r[0] for r in db.execute('SELECT action FROM audit_events')}
            self.assertNotIn('OLD_SYNTHETIC', actions)
            self.assertIn('KEEP_SYNTHETIC', actions)
            self.assertEqual(db.execute('SELECT count(*) FROM documents').fetchone()[0], 1)

    def test_refuses_configured_source_and_existing_destination(self):
        self.fixture()
        with patch.dict(os.environ, {'VILLAZ_DATABASE': str(self.destination)}):
            with self.assertRaises(bv.RecoveryError):
                self.run_retention()
        existing = self.root/'existing.sqlite3'
        existing.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            self.run_retention(destination_name=existing.name)
        self.assertEqual(existing.read_bytes(), b'keep')
        with self.assertRaises(bv.RecoveryError):
            self.run_retention(confirm_isolated=False)
