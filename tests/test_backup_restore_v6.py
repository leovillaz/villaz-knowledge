"""Encrypted recovery on a representative synthetic dataset."""
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_migrate_v6_dataset as dataset
from villaz_knowledge import auth_sessions, backup, backup_v6 as bv, restore_v6 as rv
from villaz_knowledge.identity_candidate import candidate_database
from villaz_knowledge.identity import create_user


@unittest.skipUnless(shutil.which('gpg'), 'GnuPG unavailable')
class BackupRestoreV6Tests(unittest.TestCase):
    migrate = dataset.RepresentativeMigrationTests.migrate
    source_hashes = dataset.RepresentativeMigrationTests.source_hashes
    insert_conversation = dataset.RepresentativeMigrationTests.insert_conversation
    uid = 'CP05 Synthetic <cp05@example.invalid>'

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='vk-gpg-')
        cls.addClassCleanup(temp.cleanup)
        cls.home = Path(temp.name)
        env = dict(os.environ, GNUPGHOME=str(cls.home))
        subprocess.run(['gpg', '--batch', '--pinentry-mode', 'loopback', '--passphrase', '',
                        '--quick-generate-key', cls.uid, 'default', 'default', '0'],
                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        output = subprocess.check_output(['gpg', '--batch', '--with-colons', '--fingerprint', '--list-keys'], env=env, stderr=subprocess.DEVNULL, text=True)
        cls.fingerprint = next(line.split(':')[9] for line in output.splitlines() if line.startswith('fpr:'))

    def setUp(self):
        dataset.RepresentativeMigrationTests.setUp(self)
        self.migrate()
        self.out = self.root / 'backups'
        self.out.mkdir(mode=0o700)
        self.recovery = self.root / 'recovery'
        self.recovery.mkdir(mode=0o700)
        self.target = self.recovery / 'restored.sqlite3'
        env = patch.dict(os.environ, {'GNUPGHOME': str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        mount = patch('villaz_knowledge.backup_v6.os.path.ismount', return_value=True)
        mount.start()
        self.addCleanup(mount.stop)
        with candidate_database(self.destination, version=6) as db:
            db.execute('BEGIN IMMEDIATE')
            with db:
                peer = create_user(db, username='synthetic-peer', display_name='Synthetic Peer',
                                   password='Synthetic-Peer-Password-2026', must_change_password=False)
                db.execute("INSERT INTO workspace_memberships(workspace_id, principal_id, role, created_at) VALUES (?, ?, 'viewer', unixepoch())", (self.workspace, peer))
            self.login = auth_sessions.login(db, 'legacy-admin', dataset.base.PASSWORD, origin='127.0.0.1')

    def create_backup(self):
        return self.out / bv.run_backup(self.destination, self.out, self.fingerprint, self.uid, mount=self.root)

    def recover(self, bundle, **kwargs):
        options = {'fingerprint': self.fingerprint, 'confirm_isolated': True}
        options.update(kwargs)
        return rv.restore(bundle, self.recovery, self.target.name, **options)

    def test_roundtrip_preserves_content_and_revokes_sessions(self):
        bundle = self.create_backup()
        report = self.recover(bundle)
        self.assertEqual(report, {'schema_version': 6, 'sessions_revoked': 1})
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        with candidate_database(self.destination, version=6) as source, candidate_database(self.target, version=6) as restored:
            for table in ('principals', 'users', 'credentials', 'workspaces', 'workspace_memberships', 'audit_events', 'documents', 'document_revisions', 'document_generations', 'projects', 'conversations', 'message_nodes', 'pages', 'tags', 'page_tags', 'page_references', 'page_conversations', 'conversation_projects', 'discarded_page_batches', 'discarded_workspaces', 'message_search', 'pages_search'):
                with self.subTest(table=table):
                    self.assertEqual(source.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall(), restored.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall())
            source.execute('BEGIN')
            auth_sessions.require_session(source, self.login.token)
            source.rollback()
            restored.execute('BEGIN')
            with self.assertRaises(auth_sessions.AuthenticationDenied):
                auth_sessions.require_session(restored, self.login.token)
            restored.rollback()
            auth_sessions.login(restored, 'legacy-admin', dataset.base.PASSWORD, origin='127.0.0.1')
        self.assertFalse(list(self.recovery.glob('.restore-v6-tmp-*')))

    def test_wal_snapshot(self):
        with candidate_database(self.destination, version=6) as db:
            db.execute('PRAGMA journal_mode=WAL')
            with db:
                db.execute("UPDATE conversations SET title='Committed WAL' WHERE id='conversation-a'")
            self.assertTrue(Path(str(self.destination) + '-wal').exists())
            self.recover(self.create_backup())
            with candidate_database(self.target, version=6) as restored:
                self.assertEqual(restored.execute("SELECT title FROM conversations WHERE id='conversation-a'").fetchone()[0], 'Committed WAL')

    def test_corruption_and_manifest(self):
        bundle = self.create_backup()
        cipher = bundle / bv.CIPHER
        cipher.write_bytes(cipher.read_bytes() + b'corrupt')
        with self.assertRaises(bv.RecoveryError):
            self.recover(bundle)
        (bundle / bv.MANIFEST).write_text('{"format":1}')
        with self.assertRaises(bv.RecoveryError):
            self.recover(bundle)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.recovery.glob('.restore-v6-tmp-*')))

    def test_forged_checksum_still_rejects_bad_cipher(self):
        bundle = self.create_backup()
        cipher = bundle / bv.CIPHER
        data = bytearray(cipher.read_bytes())
        data[-20] ^= 0x80
        cipher.write_bytes(data)
        manifest = bv.read_manifest(bundle)
        manifest['sha256'] = backup.checksum(cipher)
        (bundle / bv.MANIFEST).write_text(json.dumps(manifest))
        with self.assertRaises(bv.RecoveryError):
            self.recover(bundle)
        self.assertFalse(self.target.exists())

    def test_manifest_key_forgery_rejected(self):
        bundle = self.create_backup()
        manifest = bv.read_manifest(bundle)
        manifest['fingerprint'] = 'A' * 40
        (bundle / bv.MANIFEST).write_text(json.dumps(manifest))
        with self.assertRaises(bv.RecoveryError):
            self.recover(bundle, fingerprint='A' * 40)
        self.assertFalse(self.target.exists())

    def test_refuses_overwrite_sidecar_configured_target(self):
        bundle = self.create_backup()
        self.target.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.recover(bundle)
        self.assertEqual(self.target.read_bytes(), b'existing')
        self.target.unlink()
        sidecar = Path(str(self.target) + '-wal')
        sidecar.touch()
        with self.assertRaises(FileExistsError):
            self.recover(bundle)
        sidecar.unlink()
        with patch.dict(os.environ, {'VILLAZ_PRD_DATABASE': str(self.target)}):
            with self.assertRaises(bv.RecoveryError):
                self.recover(bundle)
        with self.assertRaises(bv.RecoveryError):
            self.recover(bundle, confirm_isolated=False)
        with self.assertRaises(bv.RecoveryError):
            self.recover(bundle, fingerprint='A' * 40)
        self.assertFalse(self.target.exists())

    def test_retention_preserves_legacy_invalid_sets(self):
        first = self.create_backup()
        second = self.create_backup()
        legacy = self.out / ('backup-20200101T000000000000Z-' + 'a'*32)
        legacy.mkdir()
        invalid = self.out / ('backup-v6-20200101T000000000000Z-' + 'a'*32)
        invalid.mkdir(mode=0o700)
        bv.retain(self.out, 1)
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        self.assertTrue(legacy.exists())
        self.assertTrue(invalid.exists())

    def test_backup_failure_preserves_previous(self):
        existing = self.create_backup()
        with patch.object(backup, 'encrypt', side_effect=backup.BackupError('synthetic')):
            with self.assertRaises(backup.BackupError):
                self.create_backup()
        self.assertTrue(existing.exists())
        self.assertFalse(list(self.out.glob('.backup-v6-tmp-*')))
        self.assertEqual(len(list(self.out.glob('backup-v6-*'))), 1)

    def test_restore_failure_cleans_staging(self):
        bundle = self.create_backup()
        with patch.object(bv, 'validate_snapshot', side_effect=RuntimeError('synthetic')):
            with self.assertRaises(RuntimeError):
                self.recover(bundle)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.recovery.glob('.restore-v6-tmp-*')))

    def test_invalid_v5_and_nonprivate_source(self):
        self.knowledge.chmod(0o600)
        with self.assertRaises(RuntimeError):
            bv.run_backup(self.knowledge, self.out, self.fingerprint, self.uid, mount=self.root)
        self.destination.chmod(0o644)
        with self.assertRaises(bv.RecoveryError):
            self.create_backup()
        self.assertFalse(list(self.out.glob('backup-v6-*')))

    def test_lock_and_missing_mount(self):
        with backup.exclusive_lock(self.out):
            with self.assertRaises(backup.BackupError):
                self.create_backup()
        with patch('villaz_knowledge.backup_v6.os.path.ismount', return_value=False):
            with self.assertRaises(bv.RecoveryError):
                self.create_backup()
        self.assertFalse(list(self.out.glob('backup-v6-*')))
