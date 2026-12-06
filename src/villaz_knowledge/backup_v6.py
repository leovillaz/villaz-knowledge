"""Backup v6 independente da rotina legada. Linux, SQLite e GnuPG."""
import argparse
import json
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from villaz_knowledge import backup, schema_versions as sv
from villaz_knowledge.schema_integrity import validate_integrity

FORMAT = 2
CIPHER = 'backup.sqlite3.gpg'
MANIFEST = 'manifest.json'
BUNDLE_NAME = re.compile(r'backup-v6-\d{8}T\d{12}Z-[0-9a-f]{32}')


class RecoveryError(RuntimeError):
    pass


def private_directory(path):
    path = Path(path).expanduser().absolute()
    if path.resolve(strict=True) != path:
        raise RecoveryError('Diretorio deve ser canonico, sem links.')
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RecoveryError('Diretorio privado obrigatorio.')
    return path


def private_file(path):
    path = Path(path).expanduser().absolute()
    if path.resolve(strict=True) != path:
        raise RecoveryError('Arquivo deve ser canonico, sem links.')
    info = path.stat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077 or info.st_nlink != 1):
        raise RecoveryError('Arquivo privado independente obrigatorio.')
    return path


def _mount(path, mount):
    if (not os.path.ismount(mount) or not path.is_relative_to(mount)
            or path.stat().st_dev != mount.stat().st_dev):
        raise RecoveryError('Disco de dados indisponivel ou caminho fora dele.')


def validate_snapshot(db):
    db.execute('PRAGMA foreign_keys=ON')
    identity = validate_integrity(db, final_only=True)
    # FTS5 integrity-check is a special INSERT. Run only on staging.
    for table in ('message_search', 'pages_search'):
        db.execute(f'INSERT INTO {table} ({table}) VALUES (\'integrity-check\')')
    db.commit()
    return identity


def snapshot(source, destination):
    destination.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=5)) as src:
        src.execute('PRAGMA query_only=ON')
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            dst.execute('PRAGMA journal_mode=DELETE')
            validate_snapshot(dst)


def read_manifest(bundle):
    bundle = private_directory(bundle)
    if {p.name for p in bundle.iterdir()} != {CIPHER, MANIFEST}:
        raise RecoveryError('Conjunto de backup inesperado.')
    path = private_file(bundle / MANIFEST)
    private_file(bundle / CIPHER)
    if path.stat().st_size > 16384:
        raise RecoveryError('Manifesto excede limite.')
    data = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(data, dict) or data.get('format') != FORMAT
            or data.get('schema_version') != sv.FINAL_VERSION
            or data.get('application_id') != sv.FINAL_APPLICATION_ID
            or not isinstance(data.get('sha256'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', data['sha256'])
            or not isinstance(data.get('fingerprint'), str)
            or not re.fullmatch(r'[0-9A-F]{40,64}', data['fingerprint'])
            or type(data.get('cipher_bytes')) is not int
            or data['cipher_bytes'] < 16):
        raise RecoveryError('Manifesto v6 invalido.')
    return data


def verify_cipher(path, manifest):
    if path.stat().st_size != manifest['cipher_bytes'] or backup.checksum(path) != manifest['sha256']:
        raise RecoveryError('Checksum do arquivo cifrado divergente.')


def retain(directory, count=7):
    valid = []
    for item in directory.iterdir():
        if not BUNDLE_NAME.fullmatch(item.name):
            continue
        try:
            manifest = read_manifest(item)
            verify_cipher(item / CIPHER, manifest)
        except (OSError, ValueError, RuntimeError):
            continue
        valid.append(item)
    for item in sorted(valid, reverse=True)[max(1, count):]:
        # Never remove legacy, invalid or unexpected bundles.
        (item / CIPHER).unlink()
        (item / MANIFEST).unlink()
        item.rmdir()
    backup.sync_directory(directory)


def run_backup(database, directory, fingerprint, identity, *, mount):
    database = private_file(database)
    directory = private_directory(directory)
    mount = Path(mount).resolve(strict=True)
    _mount(database, mount)
    _mount(directory, mount)
    with backup.exclusive_lock(directory):
        if next(directory.glob('.backup-v6-tmp-*'), None) is not None:
            raise RecoveryError('Temporario anterior requer revisao.')
        backup.verify_recipient(fingerprint, identity)
        if shutil.disk_usage(directory).free < database.stat().st_size * 3 + 32 * 1024 * 1024:
            raise RecoveryError('Espaco insuficiente.')
        name = 'backup-v6-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ-') + uuid4().hex
        with tempfile.TemporaryDirectory(prefix='.backup-v6-tmp-', dir=directory) as folder:
            temp = Path(folder)
            plain = temp / 'snapshot.sqlite3'
            snapshot(database, plain)
            bundle = temp / 'bundle'
            bundle.mkdir(mode=0o700)
            encrypted = bundle / CIPHER
            backup.encrypt(plain, encrypted, fingerprint)
            plain.unlink()
            manifest = {'format': FORMAT, 'schema_version': sv.FINAL_VERSION,
                        'application_id': sv.FINAL_APPLICATION_ID,
                        'fingerprint': fingerprint, 'sha256': backup.checksum(encrypted),
                        'cipher_bytes': encrypted.stat().st_size,
                        'created_utc': datetime.now(timezone.utc).isoformat()}
            with (bundle / MANIFEST).open('x', encoding='utf-8') as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(manifest, stream, sort_keys=True)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            verify_cipher(encrypted, read_manifest(bundle))
            _mount(directory, mount)
            backup.sync_directory(bundle)
            os.rename(bundle, directory / name)
            backup.sync_directory(directory)
        retain(directory)
        return name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('database', 'directory', 'fingerprint', 'identity', 'mount'):
        parser.add_argument('--' + option, required=True)
    args = parser.parse_args(argv)
    def interrupted(_signum, _frame):
        raise RecoveryError('Backup interrompido.')
    signal.signal(signal.SIGTERM, interrupted)
    try:
        name = run_backup(args.database, args.directory, args.fingerprint, args.identity, mount=args.mount)
    except (OSError, ValueError, RuntimeError, backup.BackupError, sqlite3.Error, subprocess.SubprocessError, KeyboardInterrupt):
        print('Backup v6 nao concluido; verificar configuracao, integridade e GPG.')
        return 1
    print(json.dumps({'status': 'ok', 'bundle': name}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
