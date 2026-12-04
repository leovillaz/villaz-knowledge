"""Gerenciamento de contas e sessões — F4-CP04-A."""

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge import authorization as acl
from villaz_knowledge import identity
from villaz_knowledge.auth import PASSWORD_HASHER


class AccountConflict(ValueError):
    """Estado concorrente ou alteração administrativa proibida."""


def _records(cursor):
    columns = [column[0] for column in cursor.description]
    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


def require_administrator(db, token, *, recent=False):
    context = auth.require_session(db, token)

    if context.global_role != "administrator":
        raise acl.PermissionDenied(
            "Administração não autorizada."
        )

    if recent:
        auth.require_recent_authentication(context)

    return context


USER_COLUMNS = """
    p.id,
    u.username,
    u.display_name,
    u.email,
    p.global_role,
    p.status,
    p.created_at,
    p.updated_at,
    c.credential_version,
    c.must_change_password
"""

USER_SOURCE = """
    FROM principals p
    JOIN users u ON u.principal_id=p.id
    JOIN credentials c ON c.principal_id=p.id
"""


def _account(db, principal_id):
    rows = _records(db.execute(
        "SELECT " + USER_COLUMNS
        + USER_SOURCE
        + " WHERE p.id=?",
        (principal_id,),
    ))

    if not rows:
        raise acl.ResourceNotFound(
            "Usuário não encontrado."
        )

    return rows[0]


def _version(account, expected):
    if (
        type(expected) is not int
        or account["credential_version"] != expected
    ):
        raise AccountConflict(
            "Conta alterada. Recarregue."
        )


def _pagination(limit, offset):
    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or type(offset) is not int
        or not 0 <= offset <= 2**63 - 1
    ):
        raise ValueError("Paginação inválida.")


def _display_name(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 200
    ):
        raise ValueError("Nome inválido.")

    return value.strip()


def _email(value):
    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError("E-mail inválido.")

    value = value.strip()

    if not value:
        return None

    if (
        len(value) > 254
        or value.count("@") != 1
        or any(character.isspace() for character in value)
        or not all(value.split("@"))
    ):
        raise ValueError("E-mail inválido.")

    return value


def list_users(db, token, *, limit=50, offset=0):
    require_administrator(db, token)
    _pagination(limit, offset)

    total = db.execute(
        "SELECT count(*) FROM users"
    ).fetchone()[0]

    rows = _records(db.execute(
        "SELECT " + USER_COLUMNS
        + USER_SOURCE
        + """
            ORDER BY u.username, p.id
            LIMIT ? OFFSET ?
        """,
        (limit, offset),
    ))

    return {"total": total, "items": rows}


def create_account(
    db, token, *,
    username, display_name, password,
    global_role="member", email=None,
):
    actor = require_administrator(
        db, token, recent=True
    )

    with auth._hash_slot():
        principal_id = identity.create_user(
            db,
            username=username,
            display_name=_display_name(display_name),
            email=_email(email),
            password=password,
            global_role=global_role,
            must_change_password=True,
        )

    auth._audit(
        db,
        "ACCOUNT_CREATED",
        "success",
        actor=actor.principal_id,
        target=principal_id,
    )

    return _account(db, principal_id)


def change_account_access(
    db, token, principal_id, *,
    global_role, status, expected_version,
):
    actor = require_administrator(
        db, token, recent=True
    )

    if global_role not in ("administrator", "member"):
        raise ValueError("Papel inválido.")

    if status not in ("active", "disabled"):
        raise ValueError("Status inválido.")

    current = _account(db, principal_id)

    _version(current, expected_version)

    if (
        current["global_role"] == global_role
        and current["status"] == status
    ):
        return current

    if principal_id == actor.principal_id:
        raise AccountConflict(
            "Não é permitido alterar o próprio acesso administrativo."
        )

    if status == "disabled":
        if db.execute("""
            SELECT 1 FROM workspaces
            WHERE owner_id=? LIMIT 1
        """, (principal_id,)).fetchone():
            raise AccountConflict(
                "Transfira os workspaces antes de desativar a conta."
            )

    if (
        current["global_role"] == "administrator"
        and current["status"] == "active"
        and (
            status != "active"
            or global_role != "administrator"
        )
    ):
        remaining = db.execute("""
            SELECT count(*) FROM principals
            WHERE global_role='administrator'
              AND status='active'
              AND id<>?
        """, (principal_id,)).fetchone()[0]

        if not remaining:
            raise AccountConflict(
                "Último administrador ativo."
            )

    db.execute("""
        UPDATE principals
        SET global_role=?, status=?, updated_at=?
        WHERE id=?
    """, (
        global_role,
        status,
        auth._now(),
        principal_id,
    ))

    # Os triggers existentes incrementam a versão
    # das credenciais e revogam as sessões.
    auth._audit(
        db,
        "ACCOUNT_ACCESS_CHANGED",
        "success",
        actor=actor.principal_id,
        target=principal_id,
    )

    return _account(db, principal_id)


def reset_password(
    db, token, principal_id, *,
    password, expected_version,
):
    actor = require_administrator(
        db, token, recent=True
    )

    if principal_id == actor.principal_id:
        raise AccountConflict(
            "Use a troca da própria senha."
        )

    current = _account(db, principal_id)

    _version(current, expected_version)

    if current["status"] != "active":
        raise AccountConflict(
            "A conta precisa estar ativa."
        )

    identity.validate_password(password)

    with auth._hash_slot():
        password_hash = PASSWORD_HASHER.hash(password)

    auth._replace_password(
        db,
        principal_id,
        password_hash,
        temporary=True,
    )

    auth._audit(
        db,
        "ACCOUNT_PASSWORD_RESET",
        "success",
        actor=actor.principal_id,
        target=principal_id,
    )

    return _account(db, principal_id)


def profile(db, token):
    context = auth.require_session(db, token)

    user = _account(db, context.principal_id)

    return {
        key: user[key]
        for key in (
            "id",
            "username",
            "display_name",
            "email",
            "global_role",
            "must_change_password",
        )
    }


def update_profile(db, token, *, display_name, email):
    context = auth.require_session(db, token)

    db.execute("""
        UPDATE users
        SET display_name=?, email=?
        WHERE principal_id=?
    """, (
        _display_name(display_name),
        _email(email),
        context.principal_id,
    ))

    auth._audit(
        db,
        "PROFILE_UPDATED",
        "success",
        actor=context.principal_id,
        target=context.principal_id,
    )

    return profile(db, token)


def list_sessions(
    db, token, *,
    administrative=False,
    principal_id=None,
    limit=50,
    offset=0,
):
    context = (
        require_administrator(db, token)
        if administrative
        else auth.require_session(db, token)
    )

    _pagination(limit, offset)

    if not administrative:
        principal_id = context.principal_id

    elif principal_id is not None:
        _account(db, principal_id)

    now = auth._now()

    clauses = [
        "s.revoked_at IS NULL",
        "s.absolute_expires>?",
        "s.idle_expires>?",
        "p.status='active'",
        "s.credential_version=c.credential_version",
    ]

    values = [now, now]

    if principal_id is not None:
        clauses.append("s.principal_id=?")
        values.append(principal_id)

    source = """
        FROM sessions s
        JOIN principals p
            ON p.id=s.principal_id
        JOIN credentials c
            ON c.principal_id=s.principal_id
        JOIN users u
            ON u.principal_id=s.principal_id
        WHERE
    """ + " AND ".join(clauses)

    total = db.execute(
        "SELECT count(*) " + source,
        values,
    ).fetchone()[0]

    rows = _records(db.execute(
        """
        SELECT s.id, s.principal_id, u.username,
               s.created_at, s.absolute_expires,
               s.idle_expires, s.last_authenticated_at
        """ + source + """
        ORDER BY s.created_at DESC, s.id
        LIMIT ? OFFSET ?
        """,
        (*values, limit, offset),
    ))

    for row in rows:
        row["current"] = (
            row["id"] == context.session_id
        )

    return {"total": total, "items": rows}


def revoke_session(
    db, token, session_id, *,
    administrative=False,
):
    context = (
        require_administrator(
            db, token, recent=True
        )
        if administrative
        else auth.require_session(db, token)
    )

    clause = "id=? AND revoked_at IS NULL"
    parameters = [session_id]

    if not administrative:
        clause += " AND principal_id=?"
        parameters.append(context.principal_id)

    result = db.execute(
        """
        UPDATE sessions
        SET revoked_at=max(created_at, ?)
        WHERE
        """ + clause,
        (auth._now(), *parameters),
    )

    if result.rowcount != 1:
        raise acl.ResourceNotFound(
            "Sessão não encontrada."
        )

    auth._audit(
        db,
        "ADMIN_SESSION_REVOKED"
        if administrative else "SESSION_REVOKED",
        "success",
        actor=context.principal_id,
        target=session_id,
    )

    return {"status": "ok"}


def revoke_account_sessions(db, token, principal_id):
    actor = require_administrator(
        db, token, recent=True
    )

    _account(db, principal_id)

    result = db.execute("""
        UPDATE sessions
        SET revoked_at=max(created_at, ?)
        WHERE principal_id=?
          AND revoked_at IS NULL
    """, (
        auth._now(),
        principal_id,
    ))

    auth._audit(
        db,
        "ACCOUNT_SESSIONS_REVOKED",
        "success",
        actor=actor.principal_id,
        target=principal_id,
    )

    return {"revoked": result.rowcount}


def list_audit(db, token, *, limit=50, offset=0):
    require_administrator(
        db, token, recent=True
    )

    _pagination(limit, offset)

    # O administrador global não recebe acesso
    # automático aos eventos privados dos workspaces.
    source = """
        FROM audit_events
        WHERE workspace_id IS NULL
    """

    total = db.execute(
        "SELECT count(*) " + source
    ).fetchone()[0]

    rows = _records(db.execute(
        """
        SELECT id, occurred_at, actor_id,
               action, target_id, result,
               correlation_id
        """ + source + """
        ORDER BY occurred_at DESC, id
        LIMIT ? OFFSET ?
        """,
        (limit, offset),
    ))

    return {"total": total, "items": rows}
