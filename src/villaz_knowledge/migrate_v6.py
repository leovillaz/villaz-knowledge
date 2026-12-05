"""Migracao offline do legado v5 para o schema v6.

Recebe copias isoladas dos bancos legados.
Nao altera servicos, configuracoes ou bancos operacionais.
"""

import argparse
import hashlib
import json
import os
import sqlite3
import stat
import tempfile

from contextlib import closing
from pathlib import Path

from villaz_knowledge import (
    auth as legacy_auth,
    authorization as acl,
    core,
    lifecycle,
    schema_v6,
    schema_versions as sv,
    workspace_scope as scope,
)

from villaz_knowledge.identity import (
    install_identity_schema,
)

from villaz_knowledge.auth_sessions import (
    install_authentication_schema,
)

from villaz_knowledge.identity_candidate import (
    _import_legacy_admin,
    candidate_database,
)

from villaz_knowledge.schema_integrity import (
    validate_integrity,
)
from villaz_knowledge.search_integrity import (
    validate_search_projection, SearchProjectionError,
)


class MigrationError(RuntimeError):
    """Migracao recusada ou inconsistente."""


def _quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _sidecars(path):
    return tuple(
        Path(str(path) + suffix)
        for suffix in ("-wal", "-shm", "-journal")
    )


def _source(path):
    path = Path(path)

    if path.is_symlink():
        raise MigrationError("Link de origem nao permitido.")

    path = path.resolve(strict=True)

    if not path.is_file():
        raise MigrationError("Origem invalida.")

    return path


def _destination(path):
    path = Path(path)

    parent = path.parent.resolve(strict=True)

    info = parent.stat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise PermissionError(
            "Diretorio de destino deve ser privado."
        )

    destination = parent / path.name

    for item in (destination, *_sidecars(destination)):
        if os.path.lexists(item):
            raise FileExistsError(
                "Destino ou arquivo auxiliar existente."
            )

    return destination


def _read_only(path):
    return sqlite3.connect(
        path.as_uri() + "?mode=ro",
        uri=True,
        timeout=5,
    )


def _check_sqlite(db):
    if db.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:
        raise MigrationError("Integridade SQLite invalida.")

    if db.execute(
        "PRAGMA foreign_key_check"
    ).fetchone():
        raise MigrationError("Chaves estrangeiras invalidas.")


def _snapshot(source, destination, version):
    destination.touch(
        mode=0o600,
        exist_ok=False,
    )

    with closing(_read_only(source)) as original:
        original.execute("PRAGMA query_only=ON")
        original.execute("BEGIN")

        current = original.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if current != version:
            raise MigrationError(
                "Versao de origem incompativel."
            )

        with closing(
            sqlite3.connect(destination)
        ) as copy:

            original.backup(copy)

            copy.execute("PRAGMA foreign_keys=ON")
            copy.execute("PRAGMA journal_mode=DELETE")

            _check_sqlite(copy)

        original.rollback()


def _legacy_columns(db):
    result = {}

    for schema, table, kind, *_ in db.execute(
        "PRAGMA table_list"
    ):

        if (
            schema != "main"
            or kind not in ("table", "virtual")
            or table.startswith("sqlite_")
        ):
            continue

        columns = tuple(
            row[1]
            for row in db.execute(
                f"PRAGMA table_info({_quote(table)})"
            )
        )

        if columns:
            result[table] = columns

    return result


def _inventory(db, projections):
    """Hashes logicos sem registrar conteudo privado."""

    result = {}

    for table, columns in sorted(projections.items()):
        fields = ", ".join(
            _quote(column) for column in columns
        )

        hashes = []

        for row in db.execute(
            f"SELECT {fields} FROM {_quote(table)}"
        ):
            digest = hashlib.sha256(
                repr(tuple(row)).encode("utf-8")
            ).digest()

            hashes.append(digest)

        aggregate = hashlib.sha256()

        for digest in sorted(hashes):
            aggregate.update(digest)

        result[table] = (
            len(hashes),
            aggregate.hexdigest(),
        )

    return result


def _read_legacy_admin(path):
    with closing(_read_only(path)) as db:

        _check_sqlite(db)

        identity = (
            db.execute(
                "PRAGMA user_version"
            ).fetchone()[0],
            db.execute(
                "PRAGMA application_id"
            ).fetchone()[0],
        )

        if identity != (
            legacy_auth.SCHEMA_VERSION,
            legacy_auth.APPLICATION_ID,
        ):
            raise MigrationError(
                "Banco de autenticacao incompativel."
            )

        from villaz_knowledge.legacy_credential import validate_import_hash
        row = db.execute("SELECT password_hash FROM administrator WHERE id=1").fetchone()
        if row is None:
            raise MigrationError("Credencial legada ausente.")
        try:
            return validate_import_hash(row[0])
        except ValueError:
            raise MigrationError("Credencial legada incompatível.") from None


def _install_identity(
    db, *, username, display_name, password_hash
):
    db.execute("BEGIN IMMEDIATE")

    with db:
        install_identity_schema(db)
        install_authentication_schema(db)

        principal = _import_legacy_admin(
            db,
            username,
            display_name,
            password_hash,
        )

        db.execute(
            f"PRAGMA user_version="
            f"{sv.IDENTITY_CANDIDATE_VERSION}"
        )

        db.execute(
            f"PRAGMA application_id="
            f"{sv.CANDIDATE_APPLICATION_ID}"
        )

        _check_sqlite(db)

    return principal


def migrate_copy(
    knowledge_source,
    auth_source,
    destination,
    *,
    username,
    display_name,
    fallback_workspace_id,
    sources_offline=False,
):
    """Cria um novo banco v6 sem sobrescrever arquivos.

    As duas origens devem ser copias isoladas e
    estar sem escritores durante toda a operacao.
    """

    if sources_offline is not True:
        raise MigrationError(
            "Confirme que ambas as origens estao offline."
        )

    knowledge_source = _source(knowledge_source)
    auth_source = _source(auth_source)

    if knowledge_source.samefile(auth_source):
        raise MigrationError(
            "Os bancos de origem devem ser distintos."
        )

    destination = _destination(destination)

    with tempfile.TemporaryDirectory(
        prefix=".migration-v6-",
        dir=destination.parent,
    ) as directory:

        staging = Path(directory) / "knowledge.sqlite3"
        auth_snapshot = Path(directory) / "auth.sqlite3"

        _snapshot(
            knowledge_source, staging,
            sv.LEGACY_VERSION,
        )

        _snapshot(
            auth_source, auth_snapshot,
            legacy_auth.SCHEMA_VERSION,
        )

        password_hash = _read_legacy_admin(
            auth_snapshot
        )

        with closing(
            sqlite3.connect(staging)
        ) as db:

            db.execute("PRAGMA foreign_keys=ON")

            projections = _legacy_columns(db)
            before = _inventory(db, projections)

            owner = _install_identity(
                db,
                username=username,
                display_name=display_name,
                password_hash=password_hash,
            )

        del password_hash

        # Elimina a copia temporaria de autenticacao.
        auth_snapshot.unlink()

        with candidate_database(staging) as db:

            if not db.execute("""
                SELECT 1 FROM workspaces
                WHERE id=?
            """, (fallback_workspace_id,)).fetchone():
                raise MigrationError(
                    "Workspace de destino inexistente."
                )

            db.execute("BEGIN IMMEDIATE")

            with db:
                acl.install_workspace_acl(
                    db,
                    legacy_owner_id=owner,
                )

            scope.install_workspace_scope(
                db,
                legacy_owner_id=owner,
                fallback_workspace_id=(
                    fallback_workspace_id
                ),
            )

        lifecycle.migrate_candidate(staging)

        with candidate_database(
            staging,
            version=sv.LIFECYCLE_CANDIDATE_VERSION,
        ) as db:

            schema_v6.promote_candidate(db)

            validate_integrity(
                db, final_only=True
            )

            # FTS5 validates its internal index, not just visible rows.
            for table in ("message_search", "pages_search"):
                quoted = _quote(table)
                db.execute(
                    f"INSERT INTO {quoted} ({quoted}) VALUES ('integrity-check')"
                )
            db.commit()

            after = _inventory(db, projections)

            if before != after:

                changed = sorted(
                    name
                    for name in before
                    if before[name] != after.get(name)
                )

                raise MigrationError(
                    "Inventario legado divergente: "
                    + ", ".join(changed)
                )

            # Derived indexes must agree with their logical source, even
            # when the FTS5 structures themselves are internally consistent.
            try:
                validate_search_projection(db)
            except SearchProjectionError:
                raise MigrationError("Projecao FTS incompleta ou divergente.") from None

            if db.execute(
                "SELECT count(*) FROM sessions"
            ).fetchone()[0]:
                raise MigrationError(
                    "Sessoes legadas nao devem migrar."
                )

            report = {
                "schema_version": sv.FINAL_VERSION,
                "tables_verified": len(before),
                "workspaces": before["workspaces"][0],
                "documents": before["documents"][0],
                "revisions": (
                    before["document_revisions"][0]
                ),
                "conversations": (
                    before["conversations"][0]
                ),
                "message_nodes": (
                    before["message_nodes"][0]
                ),
            }

            db.execute("PRAGMA journal_mode=DELETE")

        for sidecar in _sidecars(staging):
            if sidecar.exists():
                raise MigrationError(
                    "Snapshot possui arquivos auxiliares."
                )

        with staging.open("rb") as handle:
            os.fsync(handle.fileno())

        # Publicacao atomica sem sobrescrita.
        os.link(staging, destination)

        directory_fd = os.open(
            destination.parent,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    return report


def _isolated_paths(directory, knowledge_name, auth_name, destination_name):
    """CLI only: operate on independent copies in a private staging folder."""
    raw = Path(directory).expanduser()
    if not raw.is_absolute() or raw.is_symlink():
        raise MigrationError("Diretorio absoluto e privado obrigatorio.")
    folder = raw.resolve(strict=True)
    info = folder.stat()
    if (not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077):
        raise MigrationError("Diretorio de ensaio deve ser privado (0700).")

    names = (knowledge_name, auth_name, destination_name)
    if len(set(names)) != 3 or any(
        not name or Path(name).name != name or name in (".", "..")
        or name.endswith(("-wal", "-shm", "-journal"))
        for name in names
    ):
        raise MigrationError("Informe tres nomes de arquivos distintos, sem caminhos.")

    paths = tuple(folder / name for name in names)
    protected = []
    for key in ("VILLAZ_DATABASE", "VILLAZ_AUTH_DATABASE", "VILLAZ_PRD_DATABASE"):
        if os.environ.get(key):
            protected.append(Path(os.environ[key]).expanduser().resolve())
    for path in paths:
        if path.is_symlink():
            raise MigrationError("Links simbolicos nao permitidos.")
        if any(path.resolve() == item or (
            path.exists() and item.exists() and path.samefile(item)
        ) for item in protected):
            raise MigrationError("Banco configurado da aplicacao nao permitido.")
        if any(os.path.lexists(sidecar) for sidecar in _sidecars(path)):
            raise MigrationError("Arquivos auxiliares presentes; use copias offline.")

    for path in paths[:2]:
        info = path.stat()
        if (not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise MigrationError("Origens devem ser arquivos privados independentes.")
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--knowledge", required=True, help="Nome da copia v5")
    parser.add_argument("--auth", required=True, help="Nome da copia auth v1")
    parser.add_argument("--destination", required=True, help="Novo nome do banco v6")
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--fallback-workspace-id", required=True)
    parser.add_argument("--confirm-isolated-offline", action="store_true",
                        help="Confirma copias independentes sem escritores")
    args = parser.parse_args(argv)

    try:
        if not args.confirm_isolated_offline:
            raise MigrationError("Confirmacao de isolamento obrigatoria.")
        knowledge, auth_path, destination = _isolated_paths(
            args.directory, args.knowledge, args.auth, args.destination,
        )
        report = migrate_copy(
            knowledge, auth_path, destination,
            username=args.username, display_name=args.display_name,
            fallback_workspace_id=args.fallback_workspace_id,
            sources_offline=True,
        )
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        # Do not log source paths, record IDs, hashes or private content.
        print(json.dumps({"status": "error", "type": type(exc).__name__}))
        return 1

    print(json.dumps({"status": "ok", **report}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
