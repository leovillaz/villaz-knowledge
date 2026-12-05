"""Propriedade e autorização de workspaces.

Fundação experimental CP03-A.
Não expõe endpoints nem autoriza acesso direto ao SQLite.
"""

import time

from dataclasses import dataclass
from enum import StrEnum
from uuid import uuid4

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge.audit_context import correlation_id
from villaz_knowledge import schema_versions as sv
from villaz_knowledge.identity import _operation
from villaz_knowledge.identity_candidate import (
    CANDIDATE_VERSION,
    CANDIDATE_APPLICATION_ID,
    LIFECYCLE_VERSION,
)


ACL_CANDIDATE_VERSION = 6003


class ResourceNotFound(LookupError):
    """Recurso inexistente ou invisível à identidade."""


class PermissionDenied(PermissionError):
    """Operação não permitida em recurso visível."""


class ACLConflict(ValueError):
    """As permissões foram alteradas desde a leitura."""


class WorkspaceRole(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class Action(StrEnum):
    READ = "read"
    SEARCH = "search"
    READ_HISTORY = "read_history"
    READ_TRASH = "read_trash"

    CREATE_PAGE = "create_page"
    EDIT_PAGE = "edit_page"
    MOVE_PAGE = "move_page"
    TRASH_PAGE = "trash_page"
    RESTORE_PAGE = "restore_page"
    MANAGE_TAGS = "manage_tags"
    MANAGE_REFERENCES = "manage_references"
    MANAGE_PROJECTS = "manage_projects"
    MANAGE_CONVERSATIONS = "manage_conversations"
    IMPORT_CONVERSATIONS = "import_conversations"

    RENAME_WORKSPACE = "rename_workspace"
    DELETE_EMPTY_WORKSPACE = "delete_empty_workspace"
    MANAGE_LIFECYCLE = "manage_lifecycle"
    RESTORE_REVISION = "restore_revision"
    MANAGE_MEMBERS = "manage_members"
    TRANSFER_OWNERSHIP = "transfer_ownership"
    TRANSFER_PAGE = "transfer_page"
    READ_WORKSPACE_AUDIT = "read_workspace_audit"


VIEWER_ACTIONS = frozenset({
    Action.READ,
    Action.SEARCH,
    Action.READ_HISTORY,
})

EDITOR_ACTIONS = VIEWER_ACTIONS | frozenset({
    Action.READ_TRASH,
    Action.CREATE_PAGE,
    Action.EDIT_PAGE,
    Action.MOVE_PAGE,
    Action.TRASH_PAGE,
    Action.RESTORE_PAGE,
    Action.MANAGE_TAGS,
    Action.MANAGE_REFERENCES,
    Action.MANAGE_PROJECTS,
    Action.MANAGE_CONVERSATIONS,
    Action.IMPORT_CONVERSATIONS,
})

OWNER_ACTIONS = EDITOR_ACTIONS | frozenset({
    Action.RENAME_WORKSPACE,
    Action.DELETE_EMPTY_WORKSPACE,
    Action.MANAGE_LIFECYCLE,
    Action.RESTORE_REVISION,
    Action.MANAGE_MEMBERS,
    Action.TRANSFER_OWNERSHIP,
    Action.TRANSFER_PAGE,
    Action.READ_WORKSPACE_AUDIT,
})

POLICIES = {
    WorkspaceRole.OWNER: OWNER_ACTIONS,
    WorkspaceRole.EDITOR: EDITOR_ACTIONS,
    WorkspaceRole.VIEWER: VIEWER_ACTIONS,
}


ACL_SCHEMA = (
    """
    CREATE TABLE workspace_memberships (
        workspace_id TEXT NOT NULL
            REFERENCES workspaces(id) ON DELETE RESTRICT,
        principal_id TEXT NOT NULL
            REFERENCES users(principal_id) ON DELETE RESTRICT,
        role TEXT NOT NULL
            CHECK(role IN ('editor', 'viewer')),
        created_at INTEGER NOT NULL,
        PRIMARY KEY(workspace_id, principal_id)
    )
    """,

    """
    CREATE INDEX memberships_by_principal
    ON workspace_memberships(principal_id, workspace_id)
    """,

    """
    CREATE INDEX workspaces_by_owner
    ON workspaces(owner_id)
    """,

    """
    CREATE TRIGGER workspace_owner_required_insert
    BEFORE INSERT ON workspaces
    WHEN NOT EXISTS (
        SELECT 1 FROM principals p
        JOIN users u ON u.principal_id=p.id
        JOIN credentials c ON c.principal_id=p.id
        WHERE p.id=NEW.owner_id
          AND p.kind='human'
          AND p.status='active'
    )
    BEGIN
        SELECT RAISE(ABORT, 'ACTIVE_OWNER_REQUIRED');
    END
    """,

    """
    CREATE TRIGGER workspace_owner_required_update
    BEFORE UPDATE OF owner_id ON workspaces
    WHEN NOT EXISTS (
        SELECT 1 FROM principals p
        JOIN users u ON u.principal_id=p.id
        JOIN credentials c ON c.principal_id=p.id
        WHERE p.id=NEW.owner_id
          AND p.kind='human'
          AND p.status='active'
    )
    OR EXISTS (
        SELECT 1 FROM workspace_memberships m
        WHERE m.workspace_id=OLD.id
          AND m.principal_id=NEW.owner_id
    )
    BEGIN
        SELECT RAISE(ABORT, 'INVALID_WORKSPACE_OWNER');
    END
    """,

    """
    CREATE TRIGGER protect_active_workspace_owner
    BEFORE UPDATE OF status ON principals
    WHEN NEW.status <> 'active'
      AND EXISTS (
          SELECT 1 FROM workspaces
          WHERE owner_id=OLD.id
      )
    BEGIN
        SELECT RAISE(ABORT, 'WORKSPACE_OWNER_REQUIRED');
    END
    """,

    """
    CREATE TRIGGER membership_validate_insert
    BEFORE INSERT ON workspace_memberships
    WHEN NOT EXISTS (
        SELECT 1 FROM principals p
        JOIN users u ON u.principal_id=p.id
        JOIN credentials c ON c.principal_id=p.id
        WHERE p.id=NEW.principal_id
          AND p.kind='human'
          AND p.status='active'
    )
    OR EXISTS (
        SELECT 1 FROM workspaces w
        WHERE w.id=NEW.workspace_id
          AND w.owner_id=NEW.principal_id
    )
    BEGIN
        SELECT RAISE(ABORT, 'INVALID_WORKSPACE_MEMBER');
    END
    """,

    """
    CREATE TRIGGER membership_identity_immutable
    BEFORE UPDATE OF workspace_id, principal_id
    ON workspace_memberships
    WHEN NEW.workspace_id IS NOT OLD.workspace_id
      OR NEW.principal_id IS NOT OLD.principal_id
    BEGIN
        SELECT RAISE(ABORT, 'MEMBERSHIP_IDENTITY_IMMUTABLE');
    END
    """,

    """
    CREATE TRIGGER membership_acl_insert
    AFTER INSERT ON workspace_memberships
    BEGIN
        UPDATE workspaces
        SET acl_version=acl_version+1
        WHERE id=NEW.workspace_id;
    END
    """,

    """
    CREATE TRIGGER membership_acl_update
    AFTER UPDATE OF role ON workspace_memberships
    WHEN NEW.role IS NOT OLD.role
    BEGIN
        UPDATE workspaces
        SET acl_version=acl_version+1
        WHERE id=NEW.workspace_id;
    END
    """,

    """
    CREATE TRIGGER membership_acl_delete
    AFTER DELETE ON workspace_memberships
    BEGIN
        UPDATE workspaces
        SET acl_version=acl_version+1
        WHERE id=OLD.workspace_id;
    END
    """,

    """
    CREATE TRIGGER ownership_acl_update
    AFTER UPDATE OF owner_id ON workspaces
    WHEN NEW.owner_id IS NOT OLD.owner_id
    BEGIN
        UPDATE workspaces
        SET acl_version=acl_version+1
        WHERE id=NEW.id;
    END
    """,
)


def _active_human(db, principal_id):
    return db.execute(
        """
        SELECT 1
        FROM principals p
        JOIN users u ON u.principal_id=p.id
        JOIN credentials c ON c.principal_id=p.id
        WHERE p.id=?
          AND p.status='active'
          AND p.kind='human'
        """,
        (principal_id,),
    ).fetchone() is not None


def install_workspace_acl(db, *, legacy_owner_id):
    """Instala a ACL exclusivamente no candidato CP02.

    Todos os workspaces da fixture legada recebem
    o proprietário explicitamente indicado.
    """

    with _operation(db):

        version = db.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        application_id = db.execute(
            "PRAGMA application_id"
        ).fetchone()[0]

        if (
            version != CANDIDATE_VERSION
            or application_id != CANDIDATE_APPLICATION_ID
        ):
            raise RuntimeError(
                "Banco incompatível com CP03-A."
            )

        if not _active_human(db, legacy_owner_id):
            raise ValueError(
                "Proprietário ativo obrigatório."
            )

        db.execute("""
            ALTER TABLE workspaces
            ADD COLUMN owner_id TEXT
            REFERENCES users(principal_id)
            ON DELETE RESTRICT
        """)

        db.execute("""
            ALTER TABLE workspaces
            ADD COLUMN acl_version INTEGER NOT NULL
            DEFAULT 1
            CHECK(
                typeof(acl_version)='integer'
                AND acl_version>=1
            )
        """)

        db.execute(
            "UPDATE workspaces SET owner_id=?",
            (legacy_owner_id,),
        )

        db.execute("""
            ALTER TABLE audit_events
            ADD COLUMN workspace_id TEXT
        """)

        for statement in ACL_SCHEMA:
            db.execute(statement)

        if db.execute(
            "PRAGMA foreign_key_check"
        ).fetchall():
            raise RuntimeError(
                "Violação de integridade referencial."
            )

        db.execute(
            f"PRAGMA user_version={ACL_CANDIDATE_VERSION}"
        )


@dataclass(frozen=True)
class WorkspaceAccess:
    workspace_id: str
    principal_id: str
    role: WorkspaceRole
    acl_version: int


def _active_workspace_sql(db):
    if not sv.supports_lifecycle(sv.read_identity(db)):
        return ""
    return "AND NOT EXISTS (SELECT 1 FROM discarded_workspaces x WHERE x.workspace_id=w.id)"


def _workspace_role(db, principal_id, workspace_id):
    row = db.execute(
        f"""
        SELECT
            w.id,
            w.acl_version,
            CASE
                WHEN w.owner_id=? THEN 'owner'
                ELSE m.role
            END AS role
        FROM workspaces w
        LEFT JOIN workspace_memberships m
            ON m.workspace_id=w.id
           AND m.principal_id=?
        WHERE w.id=?
          AND (
              w.owner_id=?
              OR m.principal_id IS NOT NULL
          )
          {_active_workspace_sql(db)}
        """,
        (
            principal_id,
            principal_id,
            workspace_id,
            principal_id,
        ),
    ).fetchone()

    if row is None:
        raise ResourceNotFound(
            "Workspace não encontrado."
        )

    return WorkspaceAccess(
        workspace_id=row[0],
        principal_id=principal_id,
        role=WorkspaceRole(row[2]),
        acl_version=row[1],
    )


def require_access(db, token, workspace_id, action):
    """Valida sessão e autorização no snapshot atual.

    O chamador deve controlar a transação.
    Escritas precisam de BEGIN IMMEDIATE.
    """

    context = auth.require_session(db, token)

    access = _workspace_role(
        db,
        context.principal_id,
        workspace_id,
    )

    if (
        not isinstance(action, Action)
        or action not in POLICIES[access.role]
    ):
        raise PermissionDenied(
            "Operação não autorizada."
        )

    return access


def list_accessible_workspaces(db, token):
    """Lista somente workspaces visíveis à sessão."""

    context = auth.require_session(db, token)

    rows = db.execute(
        f"""
        SELECT
            w.id,
            w.name,
            CASE
                WHEN w.owner_id=? THEN 'owner'
                ELSE m.role
            END AS role,
            w.acl_version
        FROM workspaces w
        LEFT JOIN workspace_memberships m
            ON m.workspace_id=w.id
           AND m.principal_id=?
        WHERE (w.owner_id=? OR m.principal_id IS NOT NULL)
          {_active_workspace_sql(db)}
        ORDER BY w.name, w.id
        """,
        (
            context.principal_id,
            context.principal_id,
            context.principal_id,
        ),
    ).fetchall()

    return [
        {
            "id": row[0],
            "name": row[1],
            "role": row[2],
            "acl_version": row[3],
        }
        for row in rows
    ]


def _check_version(access, expected):
    if (
        type(expected) is not int
        or expected != access.acl_version
    ):
        raise ACLConflict(
            "Permissões alteradas. Recarregue."
        )


def _audit(db, access, action, target_id):
    db.execute(
        """
        INSERT INTO audit_events (
            id, occurred_at, actor_id,
            action, target_id, result,
            correlation_id, workspace_id
        )
        VALUES (?, ?, ?, ?, ?, 'success', ?, ?)
        """,
        (
            str(uuid4()),
            int(time.time()),
            access.principal_id,
            action,
            target_id,
            correlation_id(),
            access.workspace_id,
        ),
    )


def set_member(
    db, token, workspace_id, principal_id,
    role, *, expected_acl_version,
):
    """Concede acesso ou altera o papel de um membro."""

    if role not in ("editor", "viewer"):
        raise ValueError("Papel inválido.")

    with auth._transaction(db):

        access = require_access(
            db, token, workspace_id,
            Action.MANAGE_MEMBERS,
        )

        auth.require_recent_authentication(
            auth.require_session(db, token)
        )

        _check_version(
            access, expected_acl_version
        )

        if principal_id == access.principal_id:
            raise ValueError(
                "O proprietário não é um membro comum."
            )

        if not _active_human(db, principal_id):
            raise ResourceNotFound(
                "Usuário indisponível."
            )

        changed = db.execute(
            """
            INSERT INTO workspace_memberships (
                workspace_id,
                principal_id,
                role,
                created_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(workspace_id, principal_id)
            DO UPDATE SET role=excluded.role
            WHERE workspace_memberships.role
                <> excluded.role
            """,
            (
                workspace_id,
                principal_id,
                role,
                int(time.time()),
            ),
        )

        if changed.rowcount:
            _audit(
                db, access,
                "WORKSPACE_MEMBER_SET",
                principal_id,
            )

        return _workspace_role(
            db, access.principal_id, workspace_id
        )


def remove_member(
    db, token, workspace_id, principal_id,
    *, expected_acl_version,
):
    """Revoga acesso ao workspace, sem revogar a conta."""

    with auth._transaction(db):

        access = require_access(
            db, token, workspace_id,
            Action.MANAGE_MEMBERS,
        )

        auth.require_recent_authentication(
            auth.require_session(db, token)
        )

        _check_version(
            access, expected_acl_version
        )

        changed = db.execute(
            """
            DELETE FROM workspace_memberships
            WHERE workspace_id=?
              AND principal_id=?
            """,
            (workspace_id, principal_id),
        )

        if changed.rowcount != 1:
            raise ResourceNotFound(
                "Membro não encontrado."
            )

        _audit(
            db, access,
            "WORKSPACE_MEMBER_REMOVED",
            principal_id,
        )

        return _workspace_role(
            db, access.principal_id, workspace_id
        )


def transfer_ownership(
    db, token, workspace_id, new_owner_id,
    *, expected_acl_version,
):
    """Transfere a propriedade de forma atômica.

    O proprietário anterior permanece como Editor.
    """

    with auth._transaction(db):

        access = require_access(
            db, token, workspace_id,
            Action.TRANSFER_OWNERSHIP,
        )

        auth.require_recent_authentication(
            auth.require_session(db, token)
        )

        _check_version(
            access, expected_acl_version
        )

        if (
            new_owner_id == access.principal_id
            or not _active_human(db, new_owner_id)
        ):
            raise ValueError(
                "Novo proprietário inválido."
            )

        removed = db.execute(
            """
            DELETE FROM workspace_memberships
            WHERE workspace_id=?
              AND principal_id=?
            """,
            (workspace_id, new_owner_id),
        )

        if removed.rowcount != 1:
            raise ResourceNotFound(
                "O novo proprietário deve ser membro."
            )

        db.execute(
            """
            UPDATE workspaces SET owner_id=?
            WHERE id=?
            """,
            (new_owner_id, workspace_id),
        )

        db.execute(
            """
            INSERT INTO workspace_memberships (
                workspace_id,
                principal_id,
                role,
                created_at
            )
            VALUES (?, ?, 'editor', ?)
            """,
            (
                workspace_id,
                access.principal_id,
                int(time.time()),
            ),
        )

        _audit(
            db, access,
            "WORKSPACE_OWNERSHIP_TRANSFERRED",
            new_owner_id,
        )

        return _workspace_role(
            db, new_owner_id, workspace_id
        )
