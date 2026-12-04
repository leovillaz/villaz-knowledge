"""Relacionamentos e gerenciamento autorizados — CP03-C2."""

import hashlib
import json
import sqlite3

from fastapi import Depends, Query, Request
from pydantic import Field

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
    core,
    knowledge,
    lifecycle,
    queries,
)

from villaz_knowledge.api.auth_v2 import dev_transport

from villaz_knowledge.api.knowledge_v2 import (
    Body,
    PageVersion,
    _authorized_page,
    _authorized_project,
    _check_page_version,
    _records,
)


class TagCreate(Body):
    name: str = Field(min_length=1, max_length=200)


class PageMove(PageVersion):
    parent_id: str | None = None
    position: int = Field(ge=0, strict=True)
    expected_parent_id: str | None
    expected_position: int = Field(ge=0, strict=True)


class PageRecover(PageVersion):
    parent_id: str | None = None


class PageProject(PageVersion):
    project_id: str | None


class TransferRequest(PageVersion):
    workspace_id: str

    expected_destination_acl_version: int = Field(
        ge=1, strict=True
    )

    expected_parent_id: str | None
    expected_position: int = Field(ge=0, strict=True)

    confirmed_count: int = Field(ge=1, strict=True)

    fingerprint: str = Field(
        pattern=r"^[a-f0-9]{64}$"
    )


def _related(
    db, table, identifier, workspace_id,
    *, active=True,
):
    """Resolve a entidade relacionada no mesmo escopo.

    Nomes de tabelas e SQL são definidos internamente.
    """

    statements = {
        "pages": """
            SELECT p.document_id
            FROM pages p
            JOIN documents d ON d.id=p.document_id
            WHERE p.document_id=?
              AND p.workspace_id=?
              AND (?=0 OR d.status='active')
        """,
        "tags": """
            SELECT id FROM tags
            WHERE id=? AND workspace_id=?
        """,
        "conversations": """
            SELECT id FROM conversations
            WHERE id=? AND workspace_id=?
        """,
        "projects": """
            SELECT id FROM projects
            WHERE id=? AND workspace_id=?
        """,
    }

    values = (identifier, workspace_id)

    if table == "pages":
        values += (int(active),)

    if not db.execute(
        statements[table], values
    ).fetchone():
        raise acl.ResourceNotFound(
            "Registro não encontrado."
        )


def _transfer_plan(
    db, token, page_id, destination,
):
    access, page = _authorized_page(
        db, token, page_id,
        acl.Action.TRANSFER_PAGE,
    )

    target = acl.require_access(
        db, token, destination,
        acl.Action.TRANSFER_PAGE,
    )

    if access.workspace_id == destination:
        raise core.WorkspaceConflict(
            "Escolha outro workspace."
        )

    subtree = (page_id, access.workspace_id)

    rows = db.execute(
        core._SUBTREE + """
            SELECT p.document_id, p.parent_id,
                   p.position, d.status, g.generation
            FROM pages p
            JOIN documents d ON d.id=p.document_id
            JOIN document_generations g
                ON g.document_id=p.document_id
            WHERE p.document_id IN subtree
            ORDER BY p.document_id
        """,
        subtree,
    ).fetchall()

    checks = (
        (
            "SELECT 1 FROM page_tags "
            "WHERE page_id IN subtree LIMIT 1",
            subtree,
        ),
        (
            "SELECT 1 FROM page_conversations "
            "WHERE page_id IN subtree LIMIT 1",
            subtree,
        ),
        (
            "SELECT 1 FROM documents "
            "WHERE id IN subtree "
            "AND project_id IS NOT NULL LIMIT 1",
            subtree,
        ),
        (
            "SELECT 1 FROM document_revisions "
            "WHERE document_id IN subtree "
            "AND project_id IS NOT NULL LIMIT 1",
            subtree,
        ),
        (
            """
            SELECT 1 FROM page_references
            WHERE workspace_id=?
              AND (source_id IN subtree)
                  <> (target_id IN subtree)
            LIMIT 1
            """,
            (*subtree, access.workspace_id),
        ),
    )

    for statement, values in checks:
        if db.execute(
            core._SUBTREE + statement, values
        ).fetchone():
            raise core.WorkspaceConflict(
                "A transferência possui vínculos incompatíveis."
            )

    references = db.execute(
        core._SUBTREE + """
            SELECT source_id, target_id
            FROM page_references
            WHERE workspace_id=?
              AND source_id IN subtree
            ORDER BY source_id, target_id
        """,
        (*subtree, access.workspace_id),
    ).fetchall()

    plan = {
        "workspace_id": destination,

        "expected_workspace_id": (
            access.workspace_id
        ),

        "expected_acl_version": (
            access.acl_version
        ),

        "expected_destination_acl_version": (
            target.acl_version
        ),

        "expected_revision": page["revision"],

        "expected_generation": page["generation"],

        "expected_parent_id": page["parent_id"],

        "expected_position": page["position"],

        "confirmed_count": len(rows),
    }

    payload = {
        "plan": plan,
        "pages": rows,
        "references": references,
        "source_name": core._get_workspace(
            db, access.workspace_id
        )["name"],
        "destination_name": core._get_workspace(
            db, destination
        )["name"],
    }

    plan["fingerprint"] = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    return access, target, plan


def register_management_routes(app, unit):

    @app.get("/api/v2/workspaces/{workspace_id}/tags")
    def workspace_tags(
        workspace_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            acl.require_access(
                db, token, workspace_id,
                acl.Action.READ,
            )

            return [
                {"id": identifier, "name": name}
                for identifier, name
                in core.list_tags(db, workspace_id)
            ]

    @app.get(
        "/api/v2/workspaces/{workspace_id}/management"
    )
    def workspace_management(
        workspace_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access = acl.require_access(
                db, token, workspace_id,
                acl.Action.READ_TRASH,
            )

            pages = _records(db.execute("""
                SELECT p.document_id AS id,
                       p.parent_id, p.position,
                       d.title, d.status, d.revision,
                       g.generation
                FROM pages p
                JOIN documents d ON d.id=p.document_id
                JOIN document_generations g
                    ON g.document_id=d.id
                WHERE p.workspace_id=?
                ORDER BY p.position, p.document_id
            """, (workspace_id,)))

            return {
                "workspace_id": workspace_id,
                "acl_version": access.acl_version,
                "pages": pages,
                "tags": [
                    {"id": identifier, "name": name}
                    for identifier, name
                    in core.list_tags(db, workspace_id)
                ],
            }

    @app.post(
        "/api/v2/workspaces/{workspace_id}/tags",
        status_code=201,
    )
    def create_tag(
        workspace_id: str,
        body: TagCreate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access = acl.require_access(
                db, token, workspace_id,
                acl.Action.MANAGE_TAGS,
            )

            identifier = core.create_tag(
                db, workspace_id, body.name
            )

            acl._audit(
                db, access,
                "TAG_CREATED", identifier,
            )

            return {
                "id": identifier,
                "name": dict(core.list_tags(
                    db, workspace_id
                ))[identifier],
            }

    @app.get("/api/v2/pages/{page_id}/tags")
    def page_tags(
        page_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access, _ = _authorized_page(
                db, token, page_id,
                acl.Action.READ,
            )

            return [
                {"id": identifier, "name": name}
                for identifier, name in core.list_tags(
                    db, access.workspace_id, page_id
                )
            ]

    @app.get("/api/v2/pages/{page_id}/references")
    def page_references(
        page_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            _authorized_page(
                db, token, page_id,
                acl.Action.READ,
            )

            return {
                key: [
                    {"id": identifier, "title": title}
                    for identifier, title
                    in core.references(
                        db, page_id, backlinks=backlinks
                    )
                ]
                for key, backlinks in (
                    ("references", False),
                    ("backlinks", True),
                )
            }

    @app.get("/api/v2/pages/{page_id}/conversations")
    def page_conversations(
        page_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access, _ = _authorized_page(
                db, token, page_id,
                acl.Action.READ,
            )

            return _records(db.execute("""
                SELECT c.id, c.title
                FROM page_conversations pc
                JOIN conversations c
                    ON c.id=pc.conversation_id
                WHERE pc.page_id=?
                  AND c.workspace_id=?
                ORDER BY c.title, c.id
            """, (page_id, access.workspace_id)))

    def register_page_relation(
        segment, table, action,
        link_operation, unlink_operation,
    ):
        def endpoint(operation, event, linking):

            def handler(
                page_id: str,
                target_id: str,
                request: Request,
                transport=Depends(dev_transport),
            ):
                with unit(
                    request, transport, write=True
                ) as (db, token):

                    access, _ = _authorized_page(
                        db, token, page_id, action,
                    )

                    _related(
                        db, table, target_id,
                        access.workspace_id,
                        active=linking,
                    )

                    operation(db, page_id, target_id)

                    acl._audit(
                        db, access, event, page_id
                    )

                    return {"status": "ok"}

            return handler

        route = (
            "/api/v2/pages/{page_id}/"
            + segment + "/{target_id}"
        )

        for method, operation, linking in (
            ("POST", link_operation, True),
            ("DELETE", unlink_operation, False),
        ):
            event = (
                f"PAGE_{segment.upper()}_"
                + ("LINKED" if linking else "UNLINKED")
            )

            app.add_api_route(
                route,
                endpoint(operation, event, linking),
                methods=[method],
                name=event.lower(),
            )

    register_page_relation(
        "tags", "tags",
        acl.Action.MANAGE_TAGS,
        core.link_tag, core.unlink_tag,
    )

    register_page_relation(
        "references", "pages",
        acl.Action.MANAGE_REFERENCES,
        core.link_reference, core.unlink_reference,
    )

    register_page_relation(
        "conversations", "conversations",
        acl.Action.MANAGE_CONVERSATIONS,
        core.link_conversation,
        core.unlink_conversation,
    )

    @app.patch("/api/v2/pages/{page_id}/project")
    def page_project(
        page_id: str,
        body: PageProject,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.EDIT_PAGE,
            )

            _check_page_version(access, page, body)

            if body.project_id is not None:
                _related(
                    db, "projects",
                    body.project_id,
                    access.workspace_id,
                )

            knowledge.update_document(
                db, page_id,
                body.expected_revision,
                title=page["title"],
                content=page["content"],
                project_id=body.project_id,
                expected_generation=(
                    body.expected_generation
                ),
            )

            acl._audit(
                db, access,
                "PAGE_PROJECT_CHANGED", page_id,
            )

            return {
                **core.get_page(db, page_id),
                "acl_version": access.acl_version,
            }

    @app.post("/api/v2/pages/{page_id}/move")
    def move_page(
        page_id: str,
        body: PageMove,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.MOVE_PAGE,
            )

            _check_page_version(access, page, body)

            if body.parent_id is not None:
                _related(
                    db, "pages", body.parent_id,
                    access.workspace_id,
                )

            result = core.move_page(
                db, page_id,
                body.parent_id,
                body.position,
                expected_location=(
                    body.expected_workspace_id,
                    body.expected_parent_id,
                    body.expected_position,
                ),
                within_transaction=True,
            )

            acl._audit(
                db, access, "PAGE_MOVED", page_id
            )

            return {
                **result,
                "acl_version": access.acl_version,
            }

    @app.post("/api/v2/pages/{page_id}/restore")
    def restore_page(
        page_id: str,
        body: PageRecover,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.RESTORE_PAGE,
                trashed=True,
            )
            lifecycle.reject_legacy_mutation(db)

            _check_page_version(access, page, body)

            parent = (
                body.parent_id
                if "parent_id" in body.model_fields_set
                else knowledge._UNSET
            )

            destination = (
                page["parent_id"]
                if parent is knowledge._UNSET
                else parent
            )

            if destination is not None:
                _related(
                    db, "pages", destination,
                    access.workspace_id,
                )

            result = core.restore_page(
                db, page_id,
                body.expected_revision,
                parent=parent,
                expected_generation=(
                    body.expected_generation
                ),
                within_transaction=True,
            )

            acl._audit(
                db, access, "PAGE_RECOVERED", page_id
            )

            return {
                **result,
                "acl_version": access.acl_version,
            }

    @app.get("/api/v2/pages/{page_id}/transfer-preview")
    def transfer_preview(
        page_id: str,
        workspace_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            _, _, plan = _transfer_plan(
                db, token, page_id, workspace_id
            )

            return plan

    @app.post("/api/v2/pages/{page_id}/transfer")
    def transfer_page(
        page_id: str,
        body: TransferRequest,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            source, target, current = _transfer_plan(
                db, token, page_id,
                body.workspace_id,
            )

            auth.require_recent_authentication(
                auth.require_session(db, token)
            )

            if current != body.model_dump():
                raise core.WorkspaceConflict(
                    "Prévia da transferência desatualizada."
                )

            result = core.transfer_page(
                db,
                page_id,
                body.workspace_id,
                expected_location=(
                    body.expected_workspace_id,
                    body.expected_parent_id,
                    body.expected_position,
                ),
                within_transaction=True,
            )

            acl._audit(
                db, source,
                "PAGE_TRANSFERRED_OUT", page_id,
            )

            acl._audit(
                db, target,
                "PAGE_TRANSFERRED_IN", page_id,
            )

            return {
                **result,
                "acl_version": target.acl_version,
            }

    @app.get("/api/v2/conversations/{conversation_id}")
    def conversation_details(
        conversation_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            row = db.execute("""
                SELECT workspace_id
                FROM conversations WHERE id=?
            """, (conversation_id,)).fetchone()

            if row is None:
                raise acl.ResourceNotFound(
                    "Conversa não encontrada."
                )

            acl.require_access(
                db, token, row[0],
                acl.Action.READ,
            )

            db.row_factory = sqlite3.Row

            title, paths, current = (
                queries.conversation_paths(
                    db, conversation_id
                )
            )

            projects = _records(db.execute("""
                SELECT p.id, p.name, p.status,
                       cp.created_at AS linked_at
                FROM conversation_projects cp
                JOIN projects p ON p.id=cp.project_id
                WHERE cp.conversation_id=?
                  AND p.workspace_id=?
                ORDER BY p.name, p.id
            """, (conversation_id, row[0])))

            return {
                "id": conversation_id,
                "workspace_id": row[0],
                "title": title,
                "current_path": current,
                "paths": [
                    [dict(message) for message in path]
                    for path in paths
                ],
                "projects": projects,
            }

    @app.post(
        "/api/v2/projects/{project_id}/conversations/"
        "{conversation_id}"
    )
    @app.delete(
        "/api/v2/projects/{project_id}/conversations/"
        "{conversation_id}"
    )
    def project_conversation(
        project_id: str,
        conversation_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, _ = _authorized_project(
                db, token, project_id,
                acl.Action.MANAGE_CONVERSATIONS,
            )

            _related(
                db, "conversations", conversation_id,
                access.workspace_id,
            )

            if request.method == "POST":
                knowledge.link_conversation_project(
                    db, conversation_id, project_id
                )

                event = "PROJECT_CONVERSATION_LINKED"

            else:
                knowledge.unlink_conversation_project(
                    db, conversation_id, project_id
                )

                event = "PROJECT_CONVERSATION_UNLINKED"

            acl._audit(
                db, access, event, project_id
            )

            return {"status": "ok"}
