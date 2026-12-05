"""Banco intermediário exclusivamente para testes do CP02.

Não representa o schema v6 definitivo.
Não deve ser utilizado em produção.
"""

import os
import sqlite3
import stat
import time

from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from villaz_knowledge import auth as legacy_auth
from villaz_knowledge import schema_versions as sv
from villaz_knowledge.database import initialize_database
from villaz_knowledge.identity import (
    install_identity_schema,
    bootstrap_administrator,
    normalize_username,
)
from villaz_knowledge.auth_sessions import (
    install_authentication_schema,
)


CANDIDATE_VERSION = 6002
LIFECYCLE_VERSION = 6005
CANDIDATE_APPLICATION_ID = 0x565A4332


class CandidateError(RuntimeError):
    pass


def _validate_synthetic_source(db, version):
    if db.in_transaction:
        raise CandidateError(
            "Origem possui transação aberta."
        )

    databases = db.execute(
        "PRAGMA database_list"
    ).fetchall()

    if any(row[2] for row in databases):
        raise CandidateError(
            "Somente origens sintéticas em memória."
        )

    if db.execute(
        "PRAGMA user_version"
    ).fetchone()[0] != version:
        raise CandidateError(
            "Versão de origem incompatível."
        )

    if db.execute(
        "PRAGMA integrity_check"
    ).fetchall() != [("ok",)]:
        raise CandidateError(
            "Origem inválida."
        )


def _import_legacy_admin(
    db, username, display_name, password_hash,
):
    identifier = str(uuid4())
    now = int(time.time())

    username = normalize_username(username)

    if (
        not isinstance(display_name, str)
        or not 1 <= len(display_name.strip()) <= 200
    ):
        raise ValueError("Nome inválido.")

    db.execute(
        """
        INSERT INTO principals
        VALUES (?, 'human', 'administrator',
                'active', ?, ?)
        """,
        (identifier, now, now),
    )

    db.execute(
        """
        INSERT INTO users
        VALUES (?, ?, ?, NULL)
        """,
        (identifier, username, display_name.strip()),
    )

    db.execute(
        """
        INSERT INTO credentials
        VALUES (?, ?, 1, 0, ?)
        """,
        (identifier, password_hash, now),
    )

    return identifier


def build_candidate(
    path,
    *,
    username,
    display_name,
    password=None,
    legacy_knowledge=None,
    legacy_identity=None,
):
    """Cria fixture nova, sem sobrescrever arquivos.

    Migração de dados reais fica reservada ao CP05.
    """

    path = Path(path).absolute()

    migrating = (
        legacy_knowledge is not None
        or legacy_identity is not None
    )

    if migrating:
        if (
            legacy_knowledge is None
            or legacy_identity is None
            or password is not None
        ):
            raise CandidateError(
                "Informe as duas origens sintéticas."
            )

        _validate_synthetic_source(
            legacy_knowledge, 5
        )

        _validate_synthetic_source(
            legacy_identity, 1
        )

        if legacy_identity.execute(
            "PRAGMA application_id"
        ).fetchone()[0] != legacy_auth.APPLICATION_ID:
            raise CandidateError(
                "Origem de autenticação incompatível."
            )

        password_hash = legacy_auth.administrator_hash(
            legacy_identity
        )

    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(str(path) + suffix):
            raise FileExistsError(path)

    fd = os.open(
        path,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
        0o600,
    )
    os.close(fd)

    try:
        with closing(sqlite3.connect(path)) as db:

            if migrating:
                legacy_knowledge.backup(db)
            else:
                initialize_database(db)

            db.execute("PRAGMA foreign_keys=ON")

            with db:
                db.execute("BEGIN IMMEDIATE")

                install_identity_schema(db)
                install_authentication_schema(db)

                if migrating:
                    principal = _import_legacy_admin(
                        db,
                        username,
                        display_name,
                        password_hash,
                    )
                else:
                    principal = bootstrap_administrator(
                        db,
                        username=username,
                        display_name=display_name,
                        password=password,
                    )

                db.execute(
                    f"PRAGMA user_version={CANDIDATE_VERSION}"
                )

                db.execute(
                    "PRAGMA application_id="
                    f"{CANDIDATE_APPLICATION_ID}"
                )

                if db.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall():
                    raise CandidateError(
                        "Violação de integridade referencial."
                    )

                if db.execute(
                    "PRAGMA integrity_check"
                ).fetchall() != [("ok",)]:
                    raise CandidateError(
                        "Banco candidato inválido."
                    )

        return principal

    except BaseException:
        path.unlink(missing_ok=True)
        raise


@contextmanager
def candidate_database(
    path, *, version=CANDIDATE_VERSION,
    factory=sqlite3.Connection,
):
    """Abre somente fixtures explicitamente identificadas."""
    versions = version if isinstance(version, tuple) else (version,)
    if not versions or any(v not in (CANDIDATE_VERSION, 6004, LIFECYCLE_VERSION, sv.FINAL_VERSION) for v in versions):
        raise CandidateError("Versão experimental inválida.")

    path = Path(path)

    if os.environ.get("VILLAZ_API_V2_PRD") == "1":
        from villaz_knowledge.production_config import configured_database
        configured_database(path)
        if sv.FINAL_VERSION not in versions:
            raise CandidateError("Schema definitivo obrigatório em PRD.")
        versions = (sv.FINAL_VERSION,)

    if path.is_symlink():
        raise CandidateError("Link não permitido.")

    try:
        info = path.stat()
    except OSError:
        raise CandidateError(
            "Banco candidato indisponível."
        ) from None

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise CandidateError(
            "Permissões inválidas."
        )

    with closing(sqlite3.connect(
        path.resolve(strict=True).as_uri() + "?mode=rw",
        uri=True,
        timeout=5,
        factory=factory,
        cached_statements=0,
    )) as db:

        current = db.execute("PRAGMA user_version").fetchone()[0]
        if (
            current not in versions

            or db.execute(
                "PRAGMA application_id"
            ).fetchone()[0] != (
                sv.FINAL_APPLICATION_ID
                if current == sv.FINAL_VERSION
                else CANDIDATE_APPLICATION_ID
            )
        ):
            raise CandidateError(
                "Identidade de banco não autorizada."
            )

        db.execute("PRAGMA foreign_keys=ON")
        if current in sv.LIFECYCLE_VERSIONS:
            db.create_function(
                "villaz_purge_target", 1,
                lambda document_id: int(
                    document_id == getattr(db, "_purge_target", None)
                ),
            )

        yield db
