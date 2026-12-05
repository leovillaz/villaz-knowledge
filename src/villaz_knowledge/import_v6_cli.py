"""Importa JSON grande em uma nova cópia v6 privada; nunca altera a origem."""
import argparse
import getpass
import json
import os
import sqlite3
import tempfile
import warnings
from pathlib import Path

from villaz_knowledge import auth_sessions as auth, chatgpt_importer as importer
from villaz_knowledge import workspace_search as search, schema_integrity as integrity
from villaz_knowledge.content_database import content_database
from villaz_knowledge.identity_candidate import candidate_database
from villaz_knowledge.migrate_v6 import _isolated_paths, _destination, _snapshot, _sidecars

CHUNK = 64 * 1024
MAX_RECORD_CHARS = 16 * 1024 * 1024


def iter_records(stream):
    """Array JSON incremental, estrito, sem materializar o arquivo inteiro."""
    decoder = json.JSONDecoder(parse_constant=importer._invalid_constant,
                               parse_float=importer._finite_float,
                               object_pairs_hook=importer._unique_object)
    buffer = ''
    eof = False

    def fill():
        nonlocal buffer, eof
        data = stream.read(CHUNK)
        if not data:
            eof = True
        buffer += data

    def skip():
        nonlocal buffer
        while True:
            buffer = buffer.lstrip(' \t\n\r')
            if buffer or eof:
                return
            fill()

    def take(expected):
        nonlocal buffer
        skip()
        if not buffer.startswith(expected):
            raise ValueError('Estrutura JSON inválida.')
        buffer = buffer[1:]

    take('[')
    skip()
    if buffer.startswith(']'):
        raise ValueError('Arquivo sem conversas.')
    while True:
        skip()
        if not buffer.startswith('{'):
            raise ValueError('Conversa deve ser objeto.')
        while True:
            try:
                record, end = decoder.raw_decode(buffer)
            except json.JSONDecodeError:
                if eof or len(buffer) >= MAX_RECORD_CHARS:
                    raise ValueError('Registro inválido ou grande demais.') from None
                fill()
                continue
            if end > MAX_RECORD_CHARS:
                raise ValueError('Registro grande demais.')
            buffer = buffer[end:]
            break
        yield record
        skip()
        if buffer.startswith(']'):
            take(']')
            skip()
            if buffer:
                raise ValueError('Conteúdo após o array.')
            return
        take(',')


def import_copy(directory, source_name, json_name, destination_name, *,
                username, password, workspace_id, confirm_isolated=False):
    if confirm_isolated is not True:
        raise ValueError('Confirmação de cópia offline obrigatória.')
    source, input_file, destination = _isolated_paths(
        directory, source_name, json_name, destination_name)
    if input_file.suffix.lower() != '.json':
        raise ValueError('Entrada JSON obrigatória.')
    destination = _destination(destination)
    report = {'imported': 0, 'skipped': 0, 'conflicts': 0}
    with tempfile.TemporaryDirectory(prefix='.import-v6-', dir=destination.parent) as tmp:
        staging = Path(tmp) / 'knowledge.sqlite3'
        _snapshot(source, staging, 6)
        with candidate_database(staging, version=6) as db:
            integrity.validate_integrity(db, final_only=True)
            login = auth.login(db, username, password, origin='127.0.0.1')
        # A única escrita de conteúdo usa a mesma capacidade e RBAC da API.
        # O arquivo só é publicado se todas as conversas forem aceitas.
        with input_file.open(encoding='utf-8') as stream, content_database(staging, writable=True) as db:
            with auth._transaction(db):
                for record in iter_records(stream):
                    auth.require_session(db, login.token, renew=True)
                    counts = search.import_chatgpt(db, login.token, workspace_id, [record])
                    if counts['conflicts']:
                        raise ValueError('Conflito de importação.')
                    for name in report:
                        report[name] += counts[name]
        with candidate_database(staging, version=6) as db:
            auth.logout(db, login.token)
            # Cópia offline: nenhuma sessão anterior deve sobreviver.
            with db:
                db.execute('UPDATE sessions SET revoked_at=max(created_at, unixepoch()) WHERE revoked_at IS NULL')
            integrity.validate_integrity(db, final_only=True)
            for table in ('pages_search', 'message_search'):
                db.execute(f"INSERT INTO {table}({table}) VALUES('integrity-check')")
            db.commit()
            db.execute('PRAGMA journal_mode=DELETE')
        if any(p.exists() for p in _sidecars(staging)):
            raise ValueError('Arquivos auxiliares presentes.')
        with staging.open('rb') as handle:
            os.fsync(handle.fileno())
        os.link(staging, destination)
        fd = os.open(destination.parent, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    parser.add_argument('--source', required=True)
    parser.add_argument('--json', required=True)
    parser.add_argument('--destination', required=True)
    parser.add_argument('--username', required=True)
    parser.add_argument('--workspace-id', required=True)
    parser.add_argument('--confirm-isolated-offline', action='store_true')
    args = parser.parse_args(argv)
    try:
        if not args.confirm_isolated_offline:
            raise ValueError('Confirmação obrigatória.')
        # Senha nunca passa por argumentos ou ambiente.
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            password = getpass.getpass('Senha: ')
        result = import_copy(args.directory, args.source, args.json, args.destination,
                             username=args.username, password=password,
                             workspace_id=args.workspace_id, confirm_isolated=True)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, LookupError, PermissionError, RecursionError, getpass.GetPassWarning, EOFError) as exc:
        print(json.dumps({'status': 'error', 'type': type(exc).__name__}))
        return 1
    print(json.dumps({'status': 'ok', **result}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
