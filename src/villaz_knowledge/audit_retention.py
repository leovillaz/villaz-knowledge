"""Retention rehearsal on an isolated v6 copy, never an operational database.

No default cutoff and no automatic deletion; publishing a new file is opt-in.
"""
import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime, time, timezone
from pathlib import Path

from villaz_knowledge import backup, backup_v6 as bv, restore_v6


def retention_copy(directory, source_name, *, before, destination_name=None, confirm_isolated=False):
    if confirm_isolated is not True:
        raise bv.RecoveryError("Confirme copia isolada e offline.")
    if type(before) is not int or not 0 < before <= int(datetime.now(timezone.utc).timestamp()):
        raise bv.RecoveryError("Limite UTC invalido.")
    directory = bv.private_directory(directory)
    if not source_name or Path(source_name).name != source_name or source_name in ('.', '..') or source_name.endswith(('-wal', '-shm', '-journal')):
        raise bv.RecoveryError("Nome de origem invalido.")
    source = bv.private_file(directory / source_name)
    for key in ("VILLAZ_DATABASE", "VILLAZ_AUTH_DATABASE", "VILLAZ_PRD_DATABASE"):
        configured = os.environ.get(key)
        if configured:
            path = Path(configured).expanduser().resolve()
            if source == path or (path.exists() and source.samefile(path)):
                raise bv.RecoveryError("Banco configurado nao permitido.")
    if any(os.path.lexists(str(source) + suffix) for suffix in ('-wal', '-shm', '-journal')):
        raise bv.RecoveryError("Use copia offline sem sidecars.")
    destination = None if destination_name is None else restore_v6.destination_path(directory, destination_name)
    with tempfile.TemporaryDirectory(prefix=".audit-retention-", dir=directory) as folder:
        staging = Path(folder) / "audit.sqlite3"
        bv.snapshot(source, staging)
        with closing(sqlite3.connect(staging)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            total = db.execute("SELECT count(*) FROM audit_events").fetchone()[0]
            eligible = db.execute("SELECT count(*) FROM audit_events WHERE occurred_at < ?", (before,)).fetchone()[0]
            report = {"schema_version": 6, "before_utc_epoch": before, "events_total": total,
                      "events_eligible": eligible, "published": False}
            if destination is None:
                return report
            with db:
                removed = db.execute("DELETE FROM audit_events WHERE occurred_at < ?", (before,)).rowcount
                if removed != eligible:
                    raise bv.RecoveryError("Contagem de retencao divergente.")
            bv.validate_snapshot(db)
            if db.execute("SELECT count(*) FROM audit_events").fetchone()[0] != total - removed:
                raise bv.RecoveryError("Inventario de auditoria divergente.")
        for suffix in ('-wal', '-shm', '-journal'):
            if os.path.lexists(str(staging) + suffix):
                raise bv.RecoveryError("Snapshot possui sidecars.")
        with staging.open('rb') as stream:
            os.fsync(stream.fileno())
        restore_v6.destination_path(directory, destination_name)
        os.link(staging, destination)
        backup.sync_directory(directory)
        return {**report, "published": True, "events_removed": removed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    parser.add_argument('--source', required=True)
    parser.add_argument('--before', required=True, help='Data YYYY-MM-DD UTC (exclusiva)')
    parser.add_argument('--destination', help='Novo arquivo; omitir para apenas simular')
    parser.add_argument('--confirm-isolated', action='store_true')
    args = parser.parse_args(argv)
    try:
        cutoff = int(datetime.combine(date.fromisoformat(args.before), time(), tzinfo=timezone.utc).timestamp())
        result = retention_copy(args.directory, args.source, before=cutoff,
                                destination_name=args.destination, confirm_isolated=args.confirm_isolated)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        print('Retencao nao concluida; verifique copia, destino e limite UTC.')
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
