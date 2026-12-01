"""Snapshots SQLite criptografados; não registra dados do banco ou erros do GPG."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from villaz_knowledge.database import SCHEMA_VERSION


class BackupError(Exception):
    pass


@contextmanager
def exclusive_lock(directory):
    fd = os.open(directory / '.backup.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BackupError('Já existe uma execução de backup em andamento.') from exc
        yield
    finally:
        os.close(fd)


def snapshot(source, destination):
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
                raise BackupError('Versão do banco incompatível.')
            if dst.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise BackupError('Snapshot não passou na verificação de integridade.')
            if dst.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise BackupError('Snapshot possui violações de chaves estrangeiras.')


def verify_recipient(fingerprint, identity):
    if not re.fullmatch(r'[0-9A-F]{40,64}', fingerprint) or not identity or '\n' in identity:
        raise BackupError('Fingerprint ou identidade inválida.')
    result = subprocess.run(['gpg', '--batch', '--no-tty', '--with-colons', '--fixed-list-mode',
                             '--fingerprint', '--list-keys', fingerprint], capture_output=True, check=False)
    if result.returncode:
        raise BackupError('Chave pública de backup não encontrada.')
    lines = result.stdout.decode('utf-8', errors='replace').splitlines()
    primaries = [line.split(':')[9] for i, line in enumerate(lines)
                 if line.startswith('fpr:') and i and lines[i - 1].startswith('pub:')]
    uids = [line.split(':')[9] for line in lines if line.startswith('uid:') and line.split(':')[1] not in ('r', 'e', 'd', 'i')]
    if primaries != [fingerprint] or identity not in uids:
        raise BackupError('Fingerprint ou identidade da chave não corresponde à configuração.')


def encrypt(snapshot_path, output, fingerprint):
    with output.open('xb') as target:
        os.chmod(output, 0o600)
        result = subprocess.run(['gpg', '--batch', '--no-tty', '--trust-model', 'always', '--cipher-algo', 'AES256',
                                 '--recipient', fingerprint, '--encrypt', '--output', '-', str(snapshot_path)],
                                stdout=target, stderr=subprocess.DEVNULL, check=False)
        target.flush()
        os.fsync(target.fileno())
    if result.returncode or output.stat().st_size < 16:
        raise BackupError('Falha na criptografia.')
    with output.open('rb') as stream:
        first = stream.read(1)[0]
    tag = (first & 0x3f) if first & 0x40 else ((first >> 2) & 0x0f)
    if not first & 0x80 or tag != 1:
        raise BackupError('Formato OpenPGP inesperado.')


def checksum(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def valid_backup(directory):
    try:
        if any((directory / name).is_symlink() for name in ('manifest.json', 'backup.sqlite3.gpg')):
            return False
        manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        return (manifest['format'] == 1 and re.fullmatch(r'[0-9a-f]{64}', manifest['sha256'])
                and checksum(directory / 'backup.sqlite3.gpg') == manifest['sha256'])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def retain(directory, count=7):
    count = max(1, count)
    valid = sorted((p for p in directory.glob('backup-*') if p.is_dir() and not p.is_symlink()
                    and re.fullmatch(r'backup-\d{8}T\d{12}Z-[0-9a-f]{32}', p.name) and valid_backup(p)),
                   key=lambda p: p.name, reverse=True)
    for old in valid[count:]:
        # Só remover diretórios com os dois arquivos esperados e nenhum link.
        files = list(old.iterdir())
        if {p.name for p in files} != {'manifest.json', 'backup.sqlite3.gpg'} or any(p.is_symlink() or not p.is_file() for p in files):
            continue
        for item in files:
            item.unlink()
        old.rmdir()


def run_backup(database, directory, fingerprint, identity, *, mount):
    if not os.path.ismount(mount):
        raise BackupError('Disco de dados não está montado.')
    database, directory, mount = Path(database), Path(directory), Path(mount).resolve()
    if not database.resolve(strict=True).is_relative_to(mount) or not directory.resolve(strict=True).is_relative_to(mount):
        raise BackupError('Origem e destino devem estar no disco de dados.')
    if directory.is_symlink() or not directory.is_dir():
        raise BackupError('Diretório de backup inválido.')
    with exclusive_lock(directory):
        if next(directory.glob('.backup-tmp-*'), None) is not None:
            raise BackupError('Há um diretório temporário de backup pendente de revisão.')
        verify_recipient(fingerprint, identity)
        day = datetime.now(timezone.utc).strftime('%Y%m%d')
        for existing in sorted(directory.glob('backup-' + day + 'T*'), reverse=True):
            if existing.is_dir() and not existing.is_symlink() and valid_backup(existing):
                manifest = json.loads((existing / 'manifest.json').read_text(encoding='utf-8'))
                if manifest.get('fingerprint') == fingerprint:
                    return existing.name
        if shutil.disk_usage(directory).free < database.stat().st_size * 2 + 32 * 1024 * 1024:
            raise BackupError('Espaço insuficiente para o backup.')
        name = 'backup-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ-') + uuid4().hex
        with tempfile.TemporaryDirectory(prefix='.backup-tmp-', dir=directory) as workspace:
            temp = Path(workspace)
            plain = temp / 'snapshot.sqlite3'
            snapshot(database, plain)
            os.chmod(plain, 0o600)
            bundle = temp / 'bundle'
            bundle.mkdir(mode=0o700)
            encrypted = bundle / 'backup.sqlite3.gpg'
            encrypt(plain, encrypted, fingerprint)
            manifest = {'format': 1, 'sha256': checksum(encrypted), 'fingerprint': fingerprint,
                        'created_utc': datetime.now(timezone.utc).isoformat()}
            manifest_path = bundle / 'manifest.json'
            with manifest_path.open('x', encoding='utf-8') as file:
                os.chmod(manifest_path, 0o600)
                json.dump(manifest, file)
                file.write('\n')
                file.flush()
                os.fsync(file.fileno())
            if not valid_backup(bundle):
                raise BackupError('Verificação do arquivo criptografado falhou.')
            if not os.path.ismount(mount):
                raise BackupError('Disco de dados não está montado.')
            sync_directory(bundle)
            os.rename(bundle, directory / name)
            sync_directory(directory)
            retain(directory)
        return name


def main():
    parser = argparse.ArgumentParser(description='Backup SQLite local criptografado.')
    parser.add_argument('--database', required=True)
    parser.add_argument('--directory', required=True)
    parser.add_argument('--fingerprint', required=True)
    parser.add_argument('--identity', required=True)
    parser.add_argument('--mount', required=True, help='Ponto de montagem que contém banco e destino.')
    args = parser.parse_args()
    def interrupted(_signum, _frame):
        raise BackupError('Backup interrompido.')
    signal.signal(signal.SIGTERM, interrupted)
    try:
        run_backup(args.database, args.directory, args.fingerprint, args.identity, mount=Path(args.mount))
    except (BackupError, OSError, sqlite3.Error, subprocess.SubprocessError, KeyboardInterrupt):
        print('Backup não concluído; consulte configuração, espaço, integridade e chave pública.')
        return 1
    print('Backup criptografado criado e checksum verificado.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
