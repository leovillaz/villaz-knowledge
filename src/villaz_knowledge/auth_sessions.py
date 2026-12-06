"""Autenticação local multiusuário.

Serviços internos destinados ao futuro schema v6.
Ainda não expostos pela API REST.
"""

import hashlib
import ipaddress
import re
import secrets
import time

from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from threading import BoundedSemaphore
from uuid import uuid4

from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

from villaz_knowledge.audit_context import correlation_id

from villaz_knowledge.identity import (
    normalize_username,
    validate_password,
    PASSWORD_HASHER,
    MAX_PASSWORD,
)


ABSOLUTE_SECONDS = 7 * 24 * 60 * 60
IDLE_SECONDS = 30 * 60
REAUTH_SECONDS = 5 * 60

LOGIN_WINDOW = 300
ACCOUNT_LIMIT = 5
ORIGIN_LIMIT = 30
GLOBAL_LIMIT = 120

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
HASH_SLOTS = BoundedSemaphore(2)


AUTHENTICATION_SCHEMA = (
    """
    CREATE TABLE login_limits (
        scope TEXT NOT NULL
            CHECK(scope IN ('account', 'origin', 'global')),
        key_hash TEXT NOT NULL,
        window_start INTEGER NOT NULL,
        attempts INTEGER NOT NULL CHECK(attempts >= 0),
        PRIMARY KEY(scope, key_hash)
    )
    """,

    """
    CREATE TABLE audit_events (
        id TEXT PRIMARY KEY NOT NULL,
        occurred_at INTEGER NOT NULL,
        actor_id TEXT
            REFERENCES principals(id) ON DELETE RESTRICT,
        action TEXT NOT NULL,
        target_id TEXT,
        result TEXT NOT NULL
            CHECK(result IN ('success', 'denied')),
        correlation_id TEXT NOT NULL
    )
    """,

    """
    CREATE INDEX audit_events_time
    ON audit_events(occurred_at, id)
    """,

    """
    CREATE TRIGGER revoke_sessions_after_credential_change
    AFTER UPDATE OF credential_version ON credentials
    WHEN NEW.credential_version <> OLD.credential_version
    BEGIN
        UPDATE sessions
        SET revoked_at = max(created_at, unixepoch())
        WHERE principal_id = NEW.principal_id
          AND revoked_at IS NULL;
    END
    """,

    """
    CREATE TRIGGER invalidate_credentials_after_role_status_change
    AFTER UPDATE OF global_role, status ON principals
    WHEN NEW.global_role IS NOT OLD.global_role
      OR NEW.status IS NOT OLD.status
    BEGIN
        UPDATE credentials
        SET credential_version = credential_version + 1
        WHERE principal_id = NEW.id;
    END
    """,

    """
    CREATE TRIGGER protect_credential_version
    BEFORE UPDATE ON credentials
    WHEN NEW.credential_version < OLD.credential_version
      OR (
          (
              NEW.password_hash IS NOT OLD.password_hash
              OR NEW.must_change_password
                  IS NOT OLD.must_change_password
          )
          AND NEW.credential_version <= OLD.credential_version
      )
    BEGIN
        SELECT RAISE(
            ABORT,
            'INVALID_CREDENTIAL_VERSION'
        );
    END
    """,
)


class AuthenticationDenied(ValueError):
    """Credenciais ou sessão inválidas."""


class PasswordChangeRequired(AuthenticationDenied):
    """A identidade possui senha temporária."""


class RecentAuthenticationRequired(AuthenticationDenied):
    """A operação exige reautenticação."""


class AuthenticationBusy(RuntimeError):
    """Capacidade de autenticação temporariamente indisponível."""


class RateLimited(AuthenticationDenied):
    def __init__(self, retry_after):
        self.retry_after = max(1, retry_after)
        super().__init__("Muitas tentativas.")


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    principal_id: str
    global_role: str
    must_change_password: bool
    absolute_expires: int
    idle_expires: int
    last_authenticated_at: int
    csrf_token: str = field(repr=False)


@dataclass(frozen=True)
class LoginResult:
    token: str = field(repr=False)
    session: SessionContext


def _now():
    return int(time.time())


def _require_transaction(db):
    if not db.in_transaction:
        raise RuntimeError("Transação obrigatória.")

    if not db.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:
        raise RuntimeError(
            "Foreign keys devem estar habilitadas."
        )


@contextmanager
def _transaction(db):
    if db.in_transaction:
        raise RuntimeError(
            "Encerre a transação anterior."
        )

    if not db.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:
        raise RuntimeError(
            "Foreign keys devem estar habilitadas."
        )

    db.execute("BEGIN IMMEDIATE")

    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def install_authentication_schema(db):
    _require_transaction(db)

    db.execute("SAVEPOINT authentication_schema")

    try:
        for statement in AUTHENTICATION_SCHEMA:
            db.execute(statement)

        db.execute("RELEASE authentication_schema")

    except BaseException:
        db.execute("ROLLBACK TO authentication_schema")
        db.execute("RELEASE authentication_schema")
        raise


def _audit(db, action, result, actor=None, target=None):
    _require_transaction(db)

    db.execute(
        """
        INSERT INTO audit_events (
            id, occurred_at, actor_id,
            action, target_id, result,
            correlation_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid4()), _now(), actor,
            action, target, result,
            correlation_id(),
        ),
    )


def _digest(value, purpose):
    return hashlib.sha256(
        purpose + value.encode("ascii")
    ).digest()


def _token_hash(token):
    if (
        not isinstance(token, str)
        or not TOKEN_PATTERN.fullmatch(token)
    ):
        raise AuthenticationDenied("Sessão inválida.")

    return _digest(token, b"session:")


def _csrf(token):
    return _digest(token, b"csrf:").hex()


def _reserve_attempt(db, username, origin, now):
    _require_transaction(db)

    try:
        origin = str(ipaddress.ip_address(origin))
    except (ValueError, TypeError):
        raise AuthenticationDenied(
            "Origem inválida."
        ) from None

    db.execute(
        """
        DELETE FROM login_limits
        WHERE window_start <= ?
        """,
        (now - LOGIN_WINDOW,),
    )

    scopes = (
        ("global", "installation", GLOBAL_LIMIT),
        ("origin", origin, ORIGIN_LIMIT),
        ("account", username, ACCOUNT_LIMIT),
    )

    pending = []

    for scope, key, limit in scopes:
        key_hash = _digest(
            key,
            scope.encode("ascii") + b":",
        ).hex()

        row = db.execute(
            """
            SELECT window_start, attempts
            FROM login_limits
            WHERE scope=? AND key_hash=?
            """,
            (scope, key_hash),
        ).fetchone()

        start, attempts = row or (now, 0)

        if attempts >= limit:
            raise RateLimited(
                start + LOGIN_WINDOW - now
            )

        pending.append(
            (scope, key_hash, start, attempts + 1)
        )

    db.executemany(
        """
        INSERT INTO login_limits
        VALUES (?, ?, ?, ?)
        ON CONFLICT(scope, key_hash)
        DO UPDATE SET
            window_start=excluded.window_start,
            attempts=excluded.attempts
        """,
        pending,
    )


def _clear_account_attempts(db, username):
    db.execute(
        """
        DELETE FROM login_limits
        WHERE scope='account' AND key_hash=?
        """,
        (_digest(username, b"account:").hex(),),
    )


@lru_cache(maxsize=1)
def _dummy_hash():
    return PASSWORD_HASHER.hash(
        secrets.token_urlsafe(32)
    )


@contextmanager
def _hash_slot():
    if not HASH_SLOTS.acquire(blocking=False):
        raise AuthenticationBusy(
            "Autenticação temporariamente ocupada."
        )

    try:
        yield
    finally:
        HASH_SLOTS.release()


def _verify(password_hash, password):
    if (
        not isinstance(password, str)
        or not 1 <= len(password) <= MAX_PASSWORD
    ):
        return False

    with _hash_slot():
        try:
            return PASSWORD_HASHER.verify(
                password_hash or _dummy_hash(),
                password,
            )
        except VerifyMismatchError:
            return False
        except UnicodeError:
            return False
        except (InvalidHashError, VerificationError):
            raise RuntimeError(
                "Credencial incompatível."
            ) from None


def _credential(db, username):
    return db.execute(
        """
        SELECT
            p.id,
            p.status,
            p.global_role,
            c.password_hash,
            c.credential_version,
            c.must_change_password
        FROM users u
        JOIN principals p ON p.id=u.principal_id
        JOIN credentials c ON c.principal_id=p.id
        WHERE u.username=?
        """,
        (username,),
    ).fetchone()


def _record_denial(db, action):
    with _transaction(db):
        _audit(db, action, "denied")


def login(
    db, username, password, *,
    origin, previous_token=None,
):
    """Verifica Argon2 fora do lock de escrita.

    Antes de criar a sessão, revalida a credencial
    e o estado da identidade em nova transação.
    """

    try:
        username = normalize_username(username)
    except ValueError:
        username = "!invalid"

    now = _now()

    with _transaction(db):
        _reserve_attempt(
            db, username, origin, now
        )
        original = _credential(db, username)

    usable = original is not None and original[1] == "active"

    verified = _verify(
        original[3] if usable else None,
        password,
    )

    if not usable or not verified:
        _record_denial(db, "LOGIN")
        raise AuthenticationDenied(
            "Credenciais inválidas."
        )

    replacement = None
    if PASSWORD_HASHER.check_needs_rehash(original[3]):
        with _hash_slot():
            replacement = PASSWORD_HASHER.hash(password)

    token = secrets.token_urlsafe(32)
    session_id = str(uuid4())
    now = _now()

    with _transaction(db):
        current = _credential(db, username)

        if current is None or tuple(current) != tuple(original):
            raise AuthenticationDenied(
                "Credenciais inválidas."
            )

        if replacement is not None:
            _replace_password(db, current[0], replacement,
                              temporary=bool(current[5]))
            _audit(db, "CREDENTIAL_REHASHED", "success", actor=current[0])
            current = _credential(db, username)

        db.execute(
            """
            INSERT INTO sessions (
                id, principal_id, token_hash,
                credential_version, created_at,
                absolute_expires, idle_expires,
                last_authenticated_at, revoked_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                session_id,
                current[0],
                _token_hash(token),
                current[4],
                now,
                now + ABSOLUTE_SECONDS,
                now + IDLE_SECONDS,
                now,
            ),
        )

        if (
            isinstance(previous_token, str)
            and TOKEN_PATTERN.fullmatch(previous_token)
        ):
            db.execute(
                """
                UPDATE sessions
                SET revoked_at=max(created_at, ?)
                WHERE token_hash=?
                  AND revoked_at IS NULL
                """,
                (now, _token_hash(previous_token)),
            )

        _clear_account_attempts(db, username)

        _audit(
            db, "LOGIN", "success",
            actor=current[0],
            target=session_id,
        )

        context = require_session(
            db, token,
            allow_restricted=True,
        )

    return LoginResult(token, context)


def require_session(
    db,
    token,
    *,
    allow_restricted=False,
    renew=False,
):
    from contextlib import nullcontext

    capability = getattr(
        db, "_session_lookup", nullcontext
    )

    with capability():
        return _require_session(
            db,
            token,
            allow_restricted=allow_restricted,
            renew=renew,
        )


def _require_session(
    db,
    token,
    *,
    allow_restricted=False,
    renew=False,
):
    """Resolve a identidade dentro da transação do chamador."""

    _require_transaction(db)

    now = _now()

    row = db.execute(
        """
        SELECT
            s.id,
            p.id,
            p.global_role,
            c.must_change_password,
            s.absolute_expires,
            s.idle_expires,
            s.last_authenticated_at
        FROM sessions s
        JOIN principals p ON p.id=s.principal_id
        JOIN credentials c ON c.principal_id=p.id
        WHERE s.token_hash=?
          AND s.revoked_at IS NULL
          AND s.absolute_expires>?
          AND s.idle_expires>?
          AND s.credential_version=c.credential_version
          AND p.status='active'
          AND p.kind='human'
        """,
        (_token_hash(token), now, now),
    ).fetchone()

    if row is None:
        raise AuthenticationDenied(
            "Sessão inválida ou expirada."
        )

    values = list(row)

    if values[3] and not allow_restricted:
        raise PasswordChangeRequired(
            "Altere a senha para continuar."
        )

    if renew:
        values[5] = min(
            values[4],
            max(values[5], now + IDLE_SECONDS),
        )

        db.execute(
            """
            UPDATE sessions
            SET idle_expires=?
            WHERE id=? AND revoked_at IS NULL
            """,
            (values[5], values[0]),
        )

    values[3] = bool(values[3])

    return SessionContext(
        *values,
        csrf_token=_csrf(token),
    )


def require_recent_authentication(context):
    if context.must_change_password:
        raise PasswordChangeRequired(
            "Altere a senha para continuar."
        )

    elapsed = _now() - context.last_authenticated_at

    if not 0 <= elapsed <= REAUTH_SECONDS:
        raise RecentAuthenticationRequired(
            "Confirme sua senha novamente."
        )


def _verified_session(
    db, token, password, *,
    origin, allow_restricted=False,
):
    """Validação de senha vinculada a uma sessão específica."""

    with _transaction(db):
        context = require_session(
            db,
            token,
            allow_restricted=allow_restricted,
        )

        username = db.execute(
            """
            SELECT username
            FROM users
            WHERE principal_id=?
            """,
            (context.principal_id,),
        ).fetchone()[0]

        _reserve_attempt(
            db, username, origin, _now()
        )

        original = tuple(
            _credential(db, username)
        )

    if not _verify(original[3], password):
        _record_denial(db, "PASSWORD_VERIFICATION")
        raise AuthenticationDenied(
            "Credenciais inválidas."
        )

    return context, username, original


def _revalidate(
    db, token, previous,
    username, original,
    *, allow_restricted=False,
):
    context = require_session(
        db, token,
        allow_restricted=allow_restricted,
    )

    current = _credential(db, username)

    if (
        context.session_id != previous.session_id
        or context.principal_id != previous.principal_id
        or current is None
        or tuple(current) != original
    ):
        raise AuthenticationDenied(
            "A identidade foi alterada."
        )

    _clear_account_attempts(db, username)

    return context


def reauthenticate(db, token, password, *, origin):
    previous, username, original = _verified_session(
        db, token, password,
        origin=origin,
    )

    with _transaction(db):
        context = _revalidate(
            db, token, previous,
            username, original,
        )

        db.execute(
            """
            UPDATE sessions
            SET last_authenticated_at=?
            WHERE id=?
            """,
            (_now(), context.session_id),
        )

        _audit(
            db, "REAUTHENTICATION", "success",
            actor=context.principal_id,
            target=context.session_id,
        )

        return require_session(db, token)


def _replace_password(
    db, principal_id, password_hash,
    *, temporary,
):
    _require_transaction(db)

    changed = db.execute(
        """
        UPDATE credentials
        SET password_hash=?,
            credential_version=credential_version+1,
            must_change_password=?,
            changed_at=?
        WHERE principal_id=?
        """,
        (
            password_hash,
            int(temporary),
            _now(),
            principal_id,
        ),
    )

    if changed.rowcount != 1:
        raise LookupError("Identidade não encontrada.")


def change_password(
    db, token, current_password,
    new_password, *, origin,
):
    validate_password(new_password)

    if current_password == new_password:
        raise ValueError(
            "Escolha uma senha diferente."
        )

    previous, username, original = _verified_session(
        db, token, current_password,
        origin=origin,
        allow_restricted=True,
    )

    with _hash_slot():
        password_hash = PASSWORD_HASHER.hash(
            new_password
        )

    with _transaction(db):
        context = _revalidate(
            db, token, previous,
            username, original,
            allow_restricted=True,
        )

        _replace_password(
            db, context.principal_id,
            password_hash,
            temporary=False,
        )

        _audit(
            db, "PASSWORD_CHANGED", "success",
            actor=context.principal_id,
            target=context.principal_id,
        )


def revoke_session(db, principal_id, session_id):
    """Revoga somente uma sessão da identidade indicada."""

    _require_transaction(db)

    changed = db.execute(
        """
        UPDATE sessions
        SET revoked_at=max(created_at, ?)
        WHERE id=?
          AND principal_id=?
          AND revoked_at IS NULL
        """,
        (_now(), session_id, principal_id),
    )

    return changed.rowcount == 1


def revoke_all_sessions(db, principal_id):
    _require_transaction(db)

    changed = db.execute(
        """
        UPDATE sessions
        SET revoked_at=max(created_at, ?)
        WHERE principal_id=?
          AND revoked_at IS NULL
        """,
        (_now(), principal_id),
    )

    return changed.rowcount


def logout(db, token):
    with _transaction(db):
        context = require_session(
            db, token,
            allow_restricted=True,
        )

        revoke_session(
            db,
            context.principal_id,
            context.session_id,
        )

        _audit(
            db, "LOGOUT", "success",
            actor=context.principal_id,
            target=context.session_id,
        )
