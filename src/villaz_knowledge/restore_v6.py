"""Recupera backup v6 para novo arquivo privado; nunca substitui banco ativo."""
import argparse
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from villaz_knowledge import backup, backup_v6 as bv


def destination_path(directory, name):
    directory = bv.private_directory(directory)
    if (not name or Path(name).name != name or name in ('.', '..')
            or name.endswith(('-wal', '-shm', '-journal'))):
        raise bv.RecoveryError('Nome de destino invalido.')
    destination = directory / name
    for key in ('VILLAZ_DATABASE', 'VILLAZ_AUTH_DATABASE', 'VILLAZ_PRD_DATABASE'):
        configured = os.environ.get(key)
        if configured and destination.resolve() == Path(configured).expanduser().resolve():
            raise bv.RecoveryError('Banco configurado nao permitido.')
    for item in (destination, *(Path(str(destination) + suffix) for suffix in ('-wal', '-shm', '-journal'))):
        if os.path.lexists(item):
            raise FileExistsError('Destino ou arquivo auxiliar existente.')
    return destination


def decrypt(cipher, plain, fingerprint):
    # GPG agent owns private-key handling; no passphrase in argv, env or logs.
    fd = os.open(plain, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        result = subprocess.run(['gpg', '--batch', '--no-tty', '--status-fd', '2',
                                 '--decrypt', str(cipher)], stdout=stream,
                                stderr=subprocess.PIPE, check=False)
        stream.flush()
        os.fsync(stream.fileno())
    status = [line.split() for line in result.stderr.decode('utf-8', errors='replace').splitlines()
              if line.startswith('[GNUPG:] ')]
    kinds = {line[1] for line in status if len(line) >= 2}
    keys = {line[3] for line in status if len(line) >= 4 and line[1] == 'DECRYPTION_KEY'}
    if (result.returncode or 'DECRYPTION_OKAY' not in kinds or 'GOODMDC' not in kinds
            or fingerprint not in keys or 'BADMDC' in kinds or 'DECRYPTION_FAILED' in kinds):
        raise bv.RecoveryError('Falha na descriptografia ou chave divergente.')


def restore(bundle, directory, name, *, fingerprint, confirm_isolated=False):
    if confirm_isolated is not True:
        raise bv.RecoveryError('Confirme restauracao isolada.')
    if not re.fullmatch(r'[0-9A-F]{40,64}', fingerprint):
        raise bv.RecoveryError('Fingerprint invalido.')
    bundle = bv.private_directory(bundle)
    manifest = bv.read_manifest(bundle)
    if manifest['fingerprint'] != fingerprint:
        raise bv.RecoveryError('Fingerprint divergente do manifesto.')
    destination = destination_path(directory, name)
    # Refuse to write into the source bundle.
    if destination.parent.is_relative_to(bundle):
        raise bv.RecoveryError('Destino deve ser independente do conjunto.')
    if next(destination.parent.glob('.restore-v6-tmp-*'), None) is not None:
        raise bv.RecoveryError('Temporario anterior requer revisao.')
    with tempfile.TemporaryDirectory(prefix='.restore-v6-tmp-', dir=destination.parent) as folder:
        staging = Path(folder)
        cipher = staging / bv.CIPHER
        shutil.copyfile(bundle / bv.CIPHER, cipher)
        os.chmod(cipher, 0o600)
        bv.verify_cipher(cipher, manifest)
        plain = staging / 'restore.sqlite3'
        decrypt(cipher, plain, fingerprint)
        with closing(sqlite3.connect(plain.as_uri() + '?mode=rw', uri=True)) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            bv.validate_snapshot(db)
            with db:
                revoked = db.execute('UPDATE sessions SET revoked_at=max(created_at, unixepoch()) WHERE revoked_at IS NULL').rowcount
            bv.validate_snapshot(db)
            if db.execute('SELECT 1 FROM sessions WHERE revoked_at IS NULL').fetchone():
                raise bv.RecoveryError('Sessoes antigas nao invalidadas.')
        for suffix in ('-wal', '-shm', '-journal'):
            if os.path.lexists(str(plain) + suffix):
                raise bv.RecoveryError('Snapshot possui arquivos auxiliares.')
        with plain.open('rb') as stream:
            os.fsync(stream.fileno())
        destination_path(directory, name)
        os.link(plain, destination)
        backup.sync_directory(destination.parent)
    return {'schema_version': 6, 'sessions_revoked': revoked}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', required=True)
    parser.add_argument('--directory', required=True)
    parser.add_argument('--destination', required=True)
    parser.add_argument('--fingerprint', required=True)
    parser.add_argument('--confirm-isolated', action='store_true')
    args = parser.parse_args(argv)
    def interrupted(_signum, _frame):
        raise bv.RecoveryError('Restauracao interrompida.')
    signal.signal(signal.SIGTERM, interrupted)
    try:
        report = restore(args.bundle, args.directory, args.destination,
                         fingerprint=args.fingerprint, confirm_isolated=args.confirm_isolated)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError, KeyboardInterrupt):
        print('Restauracao v6 nao concluida; verificar conjunto, destino, chave e integridade.')
        return 1
    print(json.dumps({'status': 'ok', **report}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
