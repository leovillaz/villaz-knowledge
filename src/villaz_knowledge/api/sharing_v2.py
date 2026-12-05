"""Compartilhamento de workspaces — F4-CP04-D."""

from contextlib import contextmanager
from typing import Literal

from fastapi import Depends, Query, Request
from pydantic import Field

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
    identity,
)

from villaz_knowledge.api.auth_v2 import (
    dev_transport,
    bound_read_token,
    csrf_token,
)

from villaz_knowledge.api.knowledge_v2 import (
    Body,
)


from villaz_knowledge.management_database import sharing_database


PREFIX = "/api/v2/workspaces/{workspace_id}"

SHARING_PATHS = frozenset({
    PREFIX + "/members",
    PREFIX + "/members/{principal_id}",
    PREFIX + "/member-lookup",
    PREFIX + "/ownership",
    PREFIX + "/audit",
})


class MembershipVersion(Body):
    expected_acl_version: int = Field(
        ge=1, strict=True
    )


class MembershipUpdate(MembershipVersion):
    role: Literal["editor", "viewer"]


class OwnershipTransfer(MembershipVersion):
    new_owner_id: str = Field(
        min_length=1, max_length=128
    )

    confirmation: str = Field(
        min_length=1, max_length=128
    )


def _records(cursor):
    columns = [
        column[0] for column in cursor.description
    ]

    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


def register_sharing_routes(app, path):

    @contextmanager
    def read_unit(request, transport):
        token = bound_read_token(
            request, transport
        )

        with sharing_database(path) as db:
            db.execute("BEGIN")

            try:
                auth.require_session(db, token)
                yield db, token

            finally:
                db.rollback()

    @contextmanager
    def write_connection(request, transport):
        token = csrf_token(
            request, transport
        )

        with sharing_database(path, writable=True) as db:
            # As operações ACL existentes controlam
            # a própria transação BEGIN IMMEDIATE.
            yield db, token

    @app.get("/api/v2/me/access-state")
    def access_state(
        request: Request,
        transport=Depends(dev_transport),
    ):
        """Consulta passiva, sem renovar inatividade."""

        with read_unit(
            request, transport
        ) as (db, token):

            return {
                "workspaces":
                    acl.list_accessible_workspaces(
                        db, token
                    ),
            }

    @app.get(PREFIX + "/members")
    def members(
        workspace_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with read_unit(
            request, transport
        ) as (db, token):

            access = acl.require_access(
                db, token, workspace_id,
                acl.Action.MANAGE_MEMBERS,
            )

            rows = _records(db.execute("""
                SELECT
                    p.id AS principal_id,
                    u.username,
                    u.display_name,
                    p.status,
                    CASE
                        WHEN p.id=w.owner_id
                        THEN 'owner'
                        ELSE m.role
                    END AS role
                FROM workspaces w
                JOIN principals p
                    ON p.id=w.owner_id
                    OR EXISTS (
                        SELECT 1
                        FROM workspace_memberships x
                        WHERE x.workspace_id=w.id
                          AND x.principal_id=p.id
                    )
                JOIN users u
                    ON u.principal_id=p.id
                LEFT JOIN workspace_memberships m
                    ON m.workspace_id=w.id
                   AND m.principal_id=p.id
                WHERE w.id=?
                ORDER BY
                    CASE WHEN p.id=w.owner_id
                         THEN 0 ELSE 1 END,
                    u.username,
                    p.id
            """, (workspace_id,)))

            return {
                "workspace_id": workspace_id,
                "acl_version": access.acl_version,
                "items": rows,
            }

    @app.get(PREFIX + "/member-lookup")
    def member_lookup(
        workspace_id: str,
        request: Request,
        username: str = Query(
            min_length=3, max_length=64
        ),
        transport=Depends(dev_transport),
    ):
        with read_unit(
            request, transport
        ) as (db, token):

            acl.require_access(
                db, token, workspace_id,
                acl.Action.MANAGE_MEMBERS,
            )

            auth.require_recent_authentication(
                auth.require_session(db, token)
            )

            username = identity.normalize_username(
                username
            )

            rows = _records(db.execute("""
                SELECT p.id AS principal_id,
                       u.username, u.display_name
                FROM users u
                JOIN principals p
                    ON p.id=u.principal_id
                WHERE u.username=?
                  AND p.kind='human'
                  AND p.status='active'
            """, (username,)))

            if not rows:
                raise acl.ResourceNotFound(
                    "Usuário não encontrado."
                )

            return rows[0]

    @app.put(PREFIX + "/members/{principal_id}")
    def update_member(
        workspace_id: str,
        principal_id: str,
        body: MembershipUpdate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with write_connection(
            request, transport
        ) as (db, token):

            updated = acl.set_member(
                db,
                token,
                workspace_id,
                principal_id,
                body.role,
                expected_acl_version=(
                    body.expected_acl_version
                ),
            )

            return {
                "workspace_id": workspace_id,
                "acl_version": updated.acl_version,
            }

    @app.delete(PREFIX + "/members/{principal_id}")
    def remove_member(
        workspace_id: str,
        principal_id: str,
        body: MembershipVersion,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with write_connection(
            request, transport
        ) as (db, token):

            updated = acl.remove_member(
                db,
                token,
                workspace_id,
                principal_id,
                expected_acl_version=(
                    body.expected_acl_version
                ),
            )

            return {
                "workspace_id": workspace_id,
                "acl_version": updated.acl_version,
            }

    @app.post(PREFIX + "/ownership")
    def transfer_ownership(
        workspace_id: str,
        body: OwnershipTransfer,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with write_connection(
            request, transport
        ) as (db, token):

            # Verificação preliminar para não expor
            # regras de negócio a identidades privadas.
            db.execute("BEGIN")

            try:
                acl.require_access(
                    db, token, workspace_id,
                    acl.Action.TRANSFER_OWNERSHIP,
                )
            finally:
                db.rollback()

            if body.confirmation != body.new_owner_id:
                raise acl.ACLConflict(
                    "Confirmação inválida."
                )

            # O serviço revalida a autorização e a ACL
            # dentro da transação efetiva de escrita.
            updated = acl.transfer_ownership(
                db,
                token,
                workspace_id,
                body.new_owner_id,
                expected_acl_version=(
                    body.expected_acl_version
                ),
            )

            return {
                "workspace_id": workspace_id,
                "owner_id": body.new_owner_id,
                "acl_version": updated.acl_version,
            }

    @app.get(PREFIX + "/audit")
    def workspace_audit(
        workspace_id: str,
        request: Request,
        limit: int = Query(25, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with read_unit(
            request, transport
        ) as (db, token):

            acl.require_access(
                db, token, workspace_id,
                acl.Action.READ_WORKSPACE_AUDIT,
            )

            total = db.execute("""
                SELECT count(*)
                FROM audit_events
                WHERE workspace_id=?
            """, (workspace_id,)).fetchone()[0]

            rows = _records(db.execute("""
                SELECT id, occurred_at, actor_id,
                       action, target_id, result,
                       correlation_id
                FROM audit_events
                WHERE workspace_id=?
                ORDER BY occurred_at DESC, id
                LIMIT ? OFFSET ?
            """, (
                workspace_id, limit, offset,
            )))

            return {
                "total": total,
                "items": rows,
            }
