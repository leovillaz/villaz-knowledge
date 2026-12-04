"""Prévias e operações de ciclo de vida autorizadas na API v2."""

from typing import Literal

from fastapi import Depends, Request
from pydantic import Field

from villaz_knowledge import auth_sessions as auth, authorization as acl, core, lifecycle
from villaz_knowledge.api.auth_v2 import dev_transport
from villaz_knowledge.api.knowledge_v2 import Body


Operation = Literal[
    "workspace-trash", "workspace-restore", "page-trash", "page-restore",
    "page-purge", "trash-empty",
]
PAGE_OPERATIONS = {"page-trash", "page-restore", "page-purge"}
OWNER_OPERATIONS = {"workspace-trash", "workspace-restore", "page-purge", "trash-empty"}
ACTIONS = {"page-trash": acl.Action.TRASH_PAGE, "page-restore": acl.Action.RESTORE_PAGE}


class CommitLifecycle(Body):
    page_id: str | None = Field(default=None, min_length=1, max_length=128)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_acl_version: int = Field(ge=1, strict=True)
    confirmation: str = Field(default="", max_length=200)


def _access(db, token, workspace_id, operation, page_id):
    lifecycle.require_schema(db)
    if (operation in PAGE_OPERATIONS) != (page_id is not None):
        raise core.WorkspaceConflict("Seleção incompatível com a operação.")
    if operation == "workspace-restore":
        principal_id = auth.require_session(db, token).principal_id
        return lifecycle.restore_access(db, principal_id, workspace_id)
    return acl.require_access(
        db, token, workspace_id, ACTIONS.get(operation, acl.Action.MANAGE_LIFECYCLE),
    )


def register_lifecycle_routes(app, unit):
    path = "/api/v2/workspaces/{workspace_id}/lifecycle/{operation}"

    @app.get("/api/v2/trashed-workspaces")
    def workspace_trash(request: Request, transport=Depends(dev_transport)):
        with unit(request, transport) as (db, token):
            lifecycle.require_schema(db)
            principal_id = auth.require_session(db, token).principal_id
            return lifecycle.discarded_workspaces(db, principal_id)

    @app.get(path)
    def preview(
        workspace_id: str, operation: Operation, request: Request,
        page_id: str | None = None, transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access = _access(db, token, workspace_id, operation, page_id)
            return lifecycle.plan(db, access, operation, page_id)[0]

    @app.post(path)
    def commit(
        workspace_id: str, operation: Operation, body: CommitLifecycle,
        request: Request, transport=Depends(dev_transport),
    ):
        with unit(request, transport, write=True) as (db, token):
            access = _access(db, token, workspace_id, operation, body.page_id)
            if operation in OWNER_OPERATIONS:
                auth.require_recent_authentication(auth.require_session(db, token))
            acl._check_version(access, body.expected_acl_version)
            preview, rows = lifecycle.plan(db, access, operation, body.page_id)
            if preview["fingerprint"] != body.fingerprint:
                raise core.WorkspaceConflict("A prévia mudou. Recarregue a operação.")
            if operation == "workspace-trash" and body.confirmation != preview["workspace_name"]:
                raise core.WorkspaceConflict("Confirmação incorreta.")
            if operation in {"page-purge", "trash-empty"} and (
                body.confirmation != "EXCLUIR" or not rows
            ):
                raise core.WorkspaceConflict("Confirmação ou seleção inválida.")
            lifecycle.perform(db, access, operation, preview, rows)
            return {"status": "ok"}
