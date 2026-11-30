"""Backups em diretórios sintéticos; nenhuma conexão com dados pessoais."""

import json
import os
import sqlite3
import shutil
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge import backup
from villaz_knowledge.database import initialize_database


class TestBackup(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / 'source.sqlite'
        self.out = self.root / 'backups'
        self.out.mkdir()
        with closing(sqlite3.connect(self.db)) as db:
            initialize_database(db)
            db.execute("INSERT INTO conversations(id,title) VALUES ('id','sintético')")
            db.commit()

    def tearDown(self):
        self.temp.cleanup()

    def run_job(self):
        return backup.run_backup(self.db, self.out, 'A' * 40, 'Teste', mount=self.root)

    def fake_encrypt(self, source, target, fingerprint):
        target.write_bytes(b'cifrado-sintetico')

    def test_snapshot_and_integrity(self):
        path = self.root / 'snapshot.sqlite'
        backup.snapshot(self.db, path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM conversations').fetchone()[0], 1)
        self.db.write_bytes(b'invalid')
        with self.assertRaises(sqlite3.DatabaseError):
            backup.snapshot(self.db, self.root / 'corrupt.sqlite')

    def test_snapshot_reads_committed_wal(self):
        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute("INSERT INTO conversations(id,title) VALUES ('wal','sintético')")
            writer.commit()
            target = self.root / 'wal-copy.sqlite'
            backup.snapshot(self.db, target)
            with closing(sqlite3.connect(target)) as copied:
                self.assertEqual(copied.execute('SELECT count(*) FROM conversations').fetchone()[0], 2)

    @patch('villaz_knowledge.backup.os.path.ismount', return_value=True)
    @patch('villaz_knowledge.backup.verify_recipient')
    def test_publication_checksum_retention_and_repeat(self, verify, mount):
        with patch('villaz_knowledge.backup.encrypt', side_effect=self.fake_encrypt):
            for _ in range(9):
                self.run_job()
        bundles = list(self.out.glob('backup-*'))
        self.assertEqual(len(bundles), 1)
        original = bundles[0]
        for day in range(1, 9):
            shutil.copytree(original, self.out / (f'backup-202001{day:02d}T000000000000Z-' + 'a' * 32))
        backup.retain(self.out)
        bundles = list(self.out.glob('backup-*'))
        self.assertEqual(len(bundles), 7)
        self.assertTrue(all(backup.valid_backup(bundle) for bundle in bundles))
        (bundles[0] / 'backup.sqlite3.gpg').write_bytes(b'corrupted')
        self.assertFalse(backup.valid_backup(bundles[0]))
        backup.retain(self.out, 0)
        self.assertTrue(bundles[0].exists())
        self.assertEqual(sum(bool(backup.valid_backup(p)) for p in self.out.glob('backup-*')), 1)

    @patch('villaz_knowledge.backup.os.path.ismount', return_value=True)
    @patch('villaz_knowledge.backup.verify_recipient')
    def test_failure_preserves_previous_and_cleans_partial(self, verify, mount):
        with patch('villaz_knowledge.backup.encrypt', side_effect=self.fake_encrypt):
            old = self.run_job()
        with patch('villaz_knowledge.backup.datetime') as clock, patch('villaz_knowledge.backup.encrypt', side_effect=backup.BackupError('falha')):
            clock.now.return_value = datetime(2035, 1, 1, tzinfo=timezone.utc)
            with self.assertRaises(backup.BackupError):
                self.run_job()
        self.assertTrue(backup.valid_backup(self.out / old))
        self.assertFalse(list(self.out.glob('.backup-tmp-*')))
        with patch('villaz_knowledge.backup.datetime') as clock, patch('villaz_knowledge.backup.encrypt', side_effect=self.fake_encrypt), patch('villaz_knowledge.backup.os.rename', side_effect=OSError('falha')):
            clock.now.return_value = datetime(2035, 1, 1, tzinfo=timezone.utc)
            with self.assertRaises(OSError):
                self.run_job()
        self.assertTrue(backup.valid_backup(self.out / old))

    @patch('villaz_knowledge.backup.os.path.ismount', return_value=True)
    @patch('villaz_knowledge.backup.verify_recipient')
    def test_lock_disk_permission_and_interruption(self, verify, mount):
        with backup.exclusive_lock(self.out):
            with self.assertRaises(backup.BackupError):
                self.run_job()
        with patch('villaz_knowledge.backup.shutil.disk_usage', return_value=shutil._ntuple_diskusage(100, 99, 1)):
            with self.assertRaises(backup.BackupError):
                self.run_job()
        with patch('villaz_knowledge.backup.snapshot', side_effect=PermissionError('privado')):
            with self.assertRaises(PermissionError):
                self.run_job()
        with patch('villaz_knowledge.backup.snapshot', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_job()
        self.assertFalse(list(self.out.glob('.backup-tmp-*')))

    def test_missing_mount_and_partial(self):
        with patch('villaz_knowledge.backup.os.path.ismount', return_value=False):
            with self.assertRaises(backup.BackupError):
                self.run_job()
        with patch('villaz_knowledge.backup.os.path.ismount', return_value=True):
            (self.out / '.backup-tmp-pendente').mkdir()
            with self.assertRaises(backup.BackupError):
                self.run_job()

    def test_private_errors_not_logged(self):
        with patch('sys.argv', ['backup', '--database', 'x', '--directory', 'x', '--fingerprint', 'x', '--identity', 'x', '--mount', '/x']), \
             patch('villaz_knowledge.backup.run_backup', side_effect=OSError('conteúdo sigiloso')), \
             patch('builtins.print') as output:
            self.assertEqual(backup.main(), 1)
            self.assertNotIn('sigiloso', str(output.call_args))

    def test_cli_passes_configured_mount(self):
        args = ['backup', '--database', 'db', '--directory', 'out', '--fingerprint', 'fp',
                '--identity', 'id', '--mount', '/synthetic-mount']
        with patch('sys.argv', args), patch('villaz_knowledge.backup.run_backup') as run:
            self.assertEqual(backup.main(), 0)
            run.assert_called_once_with('db', 'out', 'fp', 'id', mount=Path('/synthetic-mount'))

    @unittest.skipUnless(shutil.which('gpg'), 'gpg indisponível')
    def test_real_encryption_and_recovery_synthetic(self):
        home = self.root / 'gnupg'
        home.mkdir(mode=0o700)
        env = dict(os.environ, GNUPGHOME=str(home))
        subprocess.run(['gpg', '--batch', '--pinentry-mode', 'loopback', '--passphrase', '', '--quick-generate-key',
                        'Teste Sintético <backup@example.invalid>', 'default', 'default', '0'], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        keys = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint', '--list-keys'], env=env,
                              capture_output=True, check=True, text=True).stdout.splitlines()
        fingerprint = next(line.split(':')[9] for line in keys if line.startswith('fpr:'))
        with patch.dict(os.environ, {'GNUPGHOME': str(home)}), patch('villaz_knowledge.backup.os.path.ismount', return_value=True):
            bundle = self.out / backup.run_backup(self.db, self.out, fingerprint, 'Teste Sintético <backup@example.invalid>', mount=self.root)
        decrypted = self.root / 'recovered.sqlite'
        with decrypted.open('wb') as stream:
            subprocess.run(['gpg', '--batch', '--pinentry-mode', 'loopback', '--passphrase', '', '--decrypt', str(bundle / 'backup.sqlite3.gpg')],
                           env=env, stdout=stream, stderr=subprocess.DEVNULL, check=True)
        with closing(sqlite3.connect(decrypted)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(db.execute('SELECT count(*) FROM conversations').fetchone()[0], 1)
