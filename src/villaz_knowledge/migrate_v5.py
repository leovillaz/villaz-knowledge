"""Migracao v4 -> v5 por copia consistente e verificavel."""

import argparse
import hashlib
import os
import sqlite3
import tempfile

from contextlib import closing
from pathlib import Path

from villaz_knowledge.revision_schema import migrate_v4_to_v5


def integrity(connection):
    if connection.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:
        raise ValueError("Falha de integridade SQLite.")

    if connection.execute(
        "PRAGMA foreign_key_check"
    ).fetchone() is not None:
        raise ValueError("Chaves estrangeiras inconsistentes.")


def inventory(connection):
    """Inventario logico sem registrar conteudo dos documentos."""

    result = {}

    tables = [
        name
        for schema, name, kind, *_ in connection.execute(
            "PRAGMA table_list"
        )
        if schema == "main"
        and kind in {"table", "virtual"}
        and not name.startswith("sqlite_")
        and name != "document_generations"
    ]

    for name in sorted(tables):
        quoted = '"' + name.replace('"', '""') + '"'

        hashes = sorted(
            hashlib.sha256(
                repr(tuple(row)).encode("utf-8")
            ).digest()
            for row in connection.execute(
                f"SELECT * FROM {quoted}"
            )
        )

        digest = hashlib.sha256()

        for item in hashes:
            digest.update(item)

        result[name] = (
            len(hashes),
            digest.hexdigest()
        )

    return result


def migrate_copy(source, destination):
    source = Path(source).resolve(strict=True)

    destination = Path(destination)
    parent = destination.parent.resolve(strict=True)
    destination = parent / destination.name

    if not source.is_file():
        raise ValueError("Origem invalida.")

    if not parent.is_dir():
        raise ValueError("Diretorio de destino invalido.")

    if parent.stat().st_mode & 0o077:
        raise PermissionError(
            "O diretorio de destino deve ser privado (0700)."
        )

    if destination.exists() or destination.is_symlink():
        raise FileExistsError(
            "O destino ja existe; nenhuma sobrescrita permitida."
        )

    with tempfile.TemporaryDirectory(
        prefix=".migration-v5-",
        dir=parent
    ) as folder:

        staging = Path(folder) / "knowledge.sqlite3"
        staging.touch(mode=0o600, exist_ok=False)

        with closing(sqlite3.connect(
            source.as_uri() + "?mode=ro",
            uri=True
        )) as original:

            if original.execute(
                "PRAGMA user_version"
            ).fetchone()[0] != 4:
                raise ValueError(
                    "A origem deve utilizar schema v4."
                )

            with closing(sqlite3.connect(staging)) as copy:
                original.backup(copy)

                copy.execute("PRAGMA foreign_keys=ON")
                copy.execute("PRAGMA journal_mode=DELETE")

                integrity(copy)

                before = inventory(copy)

                migrate_v4_to_v5(copy)

                integrity(copy)

                after = inventory(copy)

                if before != after:
                    raise ValueError(
                        "A migracao alterou dados existentes."
                    )

                version = copy.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if version != 5:
                    raise ValueError("Schema final invalido.")

                documents = copy.execute(
                    "SELECT count(*) FROM documents"
                ).fetchone()[0]

                generations = copy.execute("""
                    SELECT count(*)
                    FROM document_generations
                    WHERE generation=1
                """).fetchone()[0]

                if documents != generations:
                    raise ValueError(
                        "Geracoes iniciais inconsistentes."
                    )

                copy.commit()

        for suffix in ("-wal", "-shm", "-journal"):
            if Path(str(staging) + suffix).exists():
                raise RuntimeError(
                    "Snapshot ainda possui arquivos auxiliares."
                )

        with staging.open("rb") as handle:
            os.fsync(handle.fileno())

        # Publicacao atomica, sem substituir arquivo existente.
        os.link(staging, destination)

    return {
        "schema_version": 5,
        "tables_verified": len(before),
        "documents": documents,
        "revisions": before["document_revisions"][0],
        "conversations": before["conversations"][0],
        "message_nodes": before["message_nodes"][0],
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument("--source", required=True)
    parser.add_argument("--destination", required=True)

    args = parser.parse_args()

    result = migrate_copy(
        args.source,
        args.destination
    )

    for key, value in result.items():
        print(f"{key}: {value}")

    print("MIGRACAO V5 CONFERIDA")


if __name__ == "__main__":
    main()
