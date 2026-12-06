"""Fundação de identidades humanas para o futuro schema v6.

Serviços internos de provisionamento.
Ainda não expostos pela API REST.
"""

import re
import sqlite3
import time

from contextlib import contextmanager
from uuid import uuid4

from villaz_knowledge.auth import (
    MIN_PASSWORD,
    MAX_PASSWORD,
    PASSWORD_HASHER,
)


IDENTITY_SCHEMA = (
    """
    CREATE TABLE principals (
        id TEXT PRIMARY KEY NOT NULL,
        kind TEXT NOT NULL DEFAULT 'human'
            CHECK(kind = 'human'),
        global_role TEXT NOT NULL
            CHECK(global_role IN ('administrator', 'member')),
        status TEXT NOT NULL DEFAULT 'active'
            CHECK(status IN ('active', 'disabled')),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    )
    """,

    """
    CREATE TABLE users (
        principal_id TEXT PRIMARY KEY NOT NULL
            REFERENCES principals(id) ON DELETE RESTRICT,
        username TEXT NOT NULL UNIQUE
            CHECK(length(username) BETWEEN 3 AND 64),
        display_name TEXT NOT NULL
            CHECK(length(trim(display_name)) BETWEEN 1 AND 200),
        email TEXT
    )
    """,

    """
    CREATE TABLE credentials (
        principal_id TEXT PRIMARY KEY NOT NULL
            REFERENCES users(principal_id) ON DELETE RESTRICT,
        password_hash TEXT NOT NULL,
        credential_version INTEGER NOT NULL DEFAULT 1
            CHECK(
                typeof(credential_version) = 'integer'
                AND credential_version >= 1
            ),
        must_change_password INTEGER NOT NULL DEFAULT 1
            CHECK(must_change_password IN (0, 1)),
        changed_at INTEGER NOT NULL
    )
    """,

    """
    CREATE TABLE sessions (
        id TEXT PRIMARY KEY NOT NULL,
        principal_id TEXT NOT NULL
            REFERENCES users(principal_id) ON DELETE RESTRICT,
        token_hash BLOB NOT NULL UNIQUE
            CHECK(
                typeof(token_hash) = 'blob'
                AND length(token_hash) = 32
            ),
        credential_version INTEGER NOT NULL
            CHECK(credential_version >= 1),
        created_at INTEGER NOT NULL,
        absolute_expires INTEGER NOT NULL,
        idle_expires INTEGER NOT NULL,
        last_authenticated_at INTEGER NOT NULL,
        revoked_at INTEGER,
        CHECK(absolute_expires > created_at),
        CHECK(idle_expires <= absolute_expires),
        CHECK(idle_expires > created_at),
        CHECK(last_authenticated_at >= created_at),
        CHECK(
            revoked_at IS NULL
            OR revoked_at >= created_at
        )
    )
    """,

    """
    CREATE INDEX principals_role_status
    ON principals(global_role, status)
    """,

    """
    CREATE INDEX sessions_by_principal
    ON sessions(principal_id, revoked_at)
    """,

    """
    CREATE INDEX sessions_expiration
    ON sessions(absolute_expires, idle_expires)
    """,

    """
    CREATE TRIGGER protect_last_administrator
    BEFORE UPDATE OF global_role, status ON principals
    WHEN OLD.global_role = 'administrator'
        AND OLD.status = 'active'
        AND (
            NEW.global_role <> 'administrator'
            OR NEW.status <> 'active'
        )
        AND NOT EXISTS (
            SELECT 1
            FROM principals
            WHERE id <> OLD.id
              AND global_role = 'administrator'
              AND status = 'active'
        )
    BEGIN
        SELECT RAISE(
            ABORT,
            'LAST_ACTIVE_ADMINISTRATOR'
        );
    END
    """,

    """
    CREATE TRIGGER protect_principal_identity
    BEFORE UPDATE OF id, kind ON principals
    WHEN NEW.id IS NOT OLD.id
        OR NEW.kind IS NOT OLD.kind
    BEGIN
        SELECT RAISE(
            ABORT,
            'IMMUTABLE_PRINCIPAL_IDENTITY'
        );
    END
    """,

    """
    CREATE TRIGGER protect_principal_deletion
    BEFORE DELETE ON principals
    BEGIN
        SELECT RAISE(
            ABORT,
            'PRINCIPAL_DELETION_DISABLED'
        );
    END
    """,
)


class IdentityConflict(ValueError):
    """Conflito no provisionamento de identidade."""


@contextmanager
def _operation(db):
    """Mantém o controle da transação no chamador."""

    if not db.in_transaction:
        raise RuntimeError(
            "Uma transação externa é obrigatória."
        )

    if not db.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:
        raise RuntimeError(
            "Foreign keys devem estar habilitadas."
        )

    db.execute("SAVEPOINT identity_operation")

    try:
        yield
        db.execute("RELEASE SAVEPOINT identity_operation")

    except BaseException:
        db.execute(
            "ROLLBACK TO SAVEPOINT identity_operation"
        )
        db.execute(
            "RELEASE SAVEPOINT identity_operation"
        )
        raise


def install_identity_schema(db):
    """Instala estruturas dentro de uma transação existente."""

    with _operation(db):
        for statement in IDENTITY_SCHEMA:
            db.execute(statement)


def normalize_username(value):
    """Normaliza o identificador local de login."""

    if not isinstance(value, str) or not value.isascii():
        raise ValueError("Username inválido.")

    username = value.strip().lower()

    if not re.fullmatch(
        r"[a-z0-9][a-z0-9._-]{2,63}",
        username,
        flags=re.ASCII,
    ):
        raise ValueError("Username inválido.")

    return username


def validate_password(password):
    if (
        not isinstance(password, str)
        or not MIN_PASSWORD <= len(password) <= MAX_PASSWORD
    ):
        raise ValueError(
            "Senha fora dos limites permitidos."
        )


def create_user(
    db,
    *,
    username,
    display_name,
    password,
    global_role="member",
    email=None,
    must_change_password=True,
):
    """Provisionamento interno.

    O chamador deve possuir autorização e transação de escrita.
    Não constitui, isoladamente, um serviço de autorização.
    """

    username = normalize_username(username)

    if not isinstance(display_name, str):
        raise ValueError("Nome de exibição inválido.")

    display_name = display_name.strip()

    if not 1 <= len(display_name) <= 200:
        raise ValueError("Nome de exibição inválido.")

    if global_role not in ("administrator", "member"):
        raise ValueError("Papel global inválido.")

    if type(must_change_password) is not bool:
        raise ValueError("Política de senha inválida.")

    if email is not None:
        if not isinstance(email, str):
            raise ValueError("E-mail inválido.")

        email = email.strip() or None

        if email is not None and len(email) > 254:
            raise ValueError("E-mail inválido.")

    validate_password(password)

    principal_id = str(uuid4())
    now = int(time.time())

    with _operation(db):

        if db.execute(
            "SELECT 1 FROM users WHERE username=?",
            (username,),
        ).fetchone():
            raise IdentityConflict(
                "Username indisponível."
            )

        password_hash = PASSWORD_HASHER.hash(password)

        db.execute(
            """
            INSERT INTO principals (
                id, kind, global_role, status,
                created_at, updated_at
            )
            VALUES (?, 'human', ?, 'active', ?, ?)
            """,
            (principal_id, global_role, now, now),
        )

        db.execute(
            """
            INSERT INTO users (
                principal_id, username,
                display_name, email
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                principal_id,
                username,
                display_name,
                email,
            ),
        )

        db.execute(
            """
            INSERT INTO credentials (
                principal_id, password_hash,
                credential_version,
                must_change_password, changed_at
            )
            VALUES (?, ?, 1, ?, ?)
            """,
            (
                principal_id,
                password_hash,
                int(must_change_password),
                now,
            ),
        )

    return principal_id


def bootstrap_administrator(
    db,
    *,
    username,
    display_name,
    password,
):
    """Provisiona a identidade administrativa inicial."""

    with _operation(db):

        if db.execute(
            "SELECT 1 FROM principals LIMIT 1"
        ).fetchone():
            raise IdentityConflict(
                "A instalação já possui identidades."
            )

        return create_user(
            db,
            username=username,
            display_name=display_name,
            password=password,
            global_role="administrator",
            must_change_password=False,
        )


def get_user(db, principal_id):
    """Retorna exclusivamente dados não secretos da conta."""

    cursor = db.execute(
        """
        SELECT
            p.id,
            p.kind,
            p.global_role,
            p.status,
            u.username,
            u.display_name,
            u.email,
            c.must_change_password
        FROM principals AS p
        JOIN users AS u
            ON u.principal_id = p.id
        JOIN credentials AS c
            ON c.principal_id = p.id
        WHERE p.id = ?
        """,
        (principal_id,),
    )

    row = cursor.fetchone()

    if row is None:
        raise LookupError("Usuário não encontrado.")

    return dict(
        zip(
            (column[0] for column in cursor.description),
            row,
        )
    )
