"""Contratos experimentais de conhecimento — CP03-C1.

Somente schema 6004, ambiente DEV e dados sintéticos.
Nenhuma rota v1 de conhecimento é montada.
"""

import logging
import sqlite3

from villaz_knowledge.content_database import (
    content_database,
)

from contextlib import contextmanager
from functools import partial
from typing import Literal

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
    workspace_scope as scope,
    core,
    knowledge,
    lifecycle,
)

from villaz_knowledge.identity_candidate import (
    candidate_database,
)
from villaz_knowledge.schema_versions import FINAL_VERSION

from villaz_knowledge.api.auth_v2 import (
    create_auth_test_app,
    dev_transport,
    bound_read_token,
    csrf_token,
)


open_scope_database = partial(
    candidate_database,
    version=scope.COMPATIBLE_SCOPE_VERSIONS,
)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceCreate(Body):
    name: str = Field(min_length=1, max_length=200)


class WorkspaceRename(WorkspaceCreate):
    expected_name: str
    expected_acl_version: int = Field(
        ge=1, strict=True
    )


class WorkspaceDelete(Body):
    confirmation: str
    expected_acl_version: int = Field(
        ge=1, strict=True
    )


class PageCreate(Body):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(
        default="", max_length=2_000_000
    )
    parent_id: str | None = None
    project_id: str | None = None


class PageVersion(Body):
    expected_workspace_id: str
    expected_acl_version: int = Field(
        ge=1, strict=True
    )
    expected_revision: int = Field(
        ge=1, strict=True
    )
    expected_generation: int = Field(
        ge=1, strict=True
    )


class PageUpdate(PageVersion):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=2_000_000)


class RevisionRestore(PageVersion):
    expected_target_created_at: str = Field(
        min_length=1, max_length=100
    )

    confirmed_delete_count: int = Field(
        ge=0, strict=True
    )


class ProjectCreate(Body):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(
        default=None, max_length=20_000
    )


class ProjectUpdate(ProjectCreate):
    expected_workspace_id: str

    expected_acl_version: int = Field(
        ge=1, strict=True
    )

    expected_updated_at: str

    status: Literal["active", "archived"] | None = None


def _records(cursor):
    names = [column[0] for column in cursor.description]

    return [
        dict(zip(names, row))
        for row in cursor.fetchall()
    ]


@contextmanager
def _read_transaction(db):
    db.execute("BEGIN")
    try:
        yield
    finally:
        db.rollback()


def _check_page_version(access, page, body):
    if (
        body.expected_workspace_id
        != access.workspace_id
    ):
        raise knowledge.RevisionConflict(
            "Workspace alterado."
        )

    acl._check_version(
        access, body.expected_acl_version
    )

    knowledge._check_revision(
        page,
        body.expected_revision,
        body.expected_generation,
    )


def _authorized_page(
    db, token, page_id, action,
    *, trashed=False,
):
    # Resolver apenas metadados de autorização primeiro.
    row = db.execute("""
        SELECT p.workspace_id, d.status
        FROM pages p
        JOIN documents d ON d.id=p.document_id
        WHERE p.document_id=?
    """, (page_id,)).fetchone()

    expected_status = (
        "trashed" if trashed else "active"
    )

    if row is None or row[1] != expected_status:
        raise acl.ResourceNotFound(
            "Página não encontrada."
        )

    if trashed:
        try:
            acl.require_access(
                db, token, row[0],
                acl.Action.READ_TRASH,
            )
        except acl.PermissionDenied:
            raise acl.ResourceNotFound(
                "Página não encontrada."
            ) from None

    access = acl.require_access(
        db, token, row[0], action
    )

    # Conteúdo e revisões somente após autorização.
    page = core.get_page(db, page_id)

    return access, page


def _authorized_project(
    db, token, project_id, action,
):
    row = db.execute("""
        SELECT workspace_id
        FROM projects
        WHERE id=?
    """, (project_id,)).fetchone()

    if row is None:
        raise acl.ResourceNotFound(
            "Projeto não encontrado."
        )

    access = acl.require_access(
        db, token, row[0], action
    )

    return access, knowledge.get_project(
        db, project_id
    )


def create_knowledge_test_app(path, *, production=False):
    app = create_auth_test_app(
        path,
        open_db=(partial(candidate_database, version=FINAL_VERSION)
                 if production else open_scope_database),
        production=production,
    )

    def record_denial(token):
        """Audita negativas sem expor o recurso solicitado."""

        try:
            with content_database(
                path, writable=True
            ) as db:

                with auth._transaction(db):
                    context = auth.require_session(
                        db,
                        token,
                        allow_restricted=True,
                    )

                    auth._audit(
                        db,
                        "ACCESS_DENIED",
                        "denied",
                        actor=context.principal_id,
                    )

        except auth.AuthenticationDenied:
            # Não atribui identidade a sessões inválidas.
            return

        except (sqlite3.Error, RuntimeError):
            logging.getLogger(__name__).warning(
                "Não foi possível registrar negativa."
            )

    @contextmanager
    def content_connection(
        request, transport, *, write=False
    ):
        token = (
            csrf_token(request, transport)
            if write
            else bound_read_token(request, transport)
        )

        try:
            with content_database(
                path, writable=write
            ) as db:
                yield db, token

        except (
            LookupError,
            acl.PermissionDenied,
            auth.AuthenticationDenied,
        ):
            record_denial(token)
            raise

    @contextmanager
    def unit(request, transport, *, write=False):

        with content_connection(
            request, transport, write=write
        ) as (db, token):

            transaction = (
                auth._transaction(db)
                if write
                else _read_transaction(db)
            )

            with transaction:
                context = auth.require_session(
                    db, token, renew=write
                )

                yield db, token

            # Leituras mantêm snapshot sem reservar
            # escritor durante toda a pesquisa.
            #
            # A renovação ocorre separadamente, após
            # nova validação da sessão, no máximo
            # quando houver ganho de pelo menos 60 s.
            if not write:
                desired = min(
                    context.absolute_expires,
                    auth._now() + auth.IDLE_SECONDS,
                )

                if desired >= context.idle_expires + 60:
                    with content_database(
                        path, writable=True
                    ) as renewal_db:

                        with auth._transaction(
                            renewal_db
                        ):
                            auth.require_session(
                                renewal_db,
                                token,
                                renew=True,
                            )

    @app.exception_handler(LookupError)
    async def not_found(request, exc):
        return JSONResponse(
            {"detail": "Registro não encontrado."},
            status_code=404,
        )

    @app.exception_handler(acl.PermissionDenied)
    async def permission_denied(request, exc):
        return JSONResponse(
            {"detail": "Operação não autorizada."},
            status_code=403,
        )

    async def conflict(request, exc):
        return JSONResponse(
            {
                "detail": (
                    "Estado alterado. Recarregue o recurso."
                )
            },
            status_code=409,
        )

    for error in (
        acl.ACLConflict,
        core.WorkspaceConflict,
        core.DuplicateWorkspace,
        knowledge.RevisionConflict,
        knowledge.ProjectConflict,
        knowledge.DuplicateAssociation,
    ):
        app.add_exception_handler(error, conflict)

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error(request, exc):
        duplicate = getattr(
            exc, "sqlite_errorcode", None
        ) in {
            sqlite3.SQLITE_CONSTRAINT_UNIQUE,
            sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY,
        }

        return JSONResponse(
            {
                "detail": (
                    "Registro ou vínculo duplicado."
                    if duplicate
                    else "Operação incompatível."
                )
            },
            status_code=409 if duplicate else 422,
        )

    @app.get(
        "/api/v1/health",
        dependencies=[Depends(dev_transport)],
    )
    def health():
        return {"status": "ok"}

    @app.get("/api/v2/runtime")
    def runtime_metadata(
        transport=Depends(dev_transport),
    ):
        database = (
            partial(candidate_database, version=FINAL_VERSION)
            if production else open_scope_database
        )

        with database(path) as db:
            db.execute("PRAGMA query_only=ON")
            version = db.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

        return {
            "environment": transport.environment,
            "schema_version": version,
        }

    @app.get("/api/v2/workspaces")
    def workspaces(
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return acl.list_accessible_workspaces(
                db, token
            )

    @app.post(
        "/api/v2/workspaces", status_code=201
    )
    def create_workspace(
        body: WorkspaceCreate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with content_connection(
            request, transport, write=True
        ) as (db, token):
            identifier = scope.create_workspace(
                db, token, body.name
            )

        return {
            "id": identifier,
            "name": core._workspace_name(body.name),
            "role": "owner",
            "acl_version": 1,
        }

    @app.patch("/api/v2/workspaces/{workspace_id}")
    def rename_workspace(
        workspace_id: str,
        body: WorkspaceRename,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access = acl.require_access(
                db, token, workspace_id,
                acl.Action.RENAME_WORKSPACE,
            )

            acl._check_version(
                access, body.expected_acl_version
            )

            current = core._get_workspace(
                db, workspace_id
            )

            if current["name"] != body.expected_name:
                raise core.WorkspaceConflict(
                    "Nome alterado."
                )

            name = core._workspace_name(body.name)

            db.execute("""
                UPDATE workspaces
                SET name=?, name_key=?, updated_at=?
                WHERE id=?
            """, (
                name,
                name.casefold(),
                knowledge._now(),
                workspace_id,
            ))

            acl._audit(
                db, access,
                "WORKSPACE_RENAMED", workspace_id,
            )

            return core._get_workspace(
                db, workspace_id
            )

    @app.delete("/api/v2/workspaces/{workspace_id}")
    def delete_workspace(
        workspace_id: str,
        body: WorkspaceDelete,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access = acl.require_access(
                db, token, workspace_id,
                acl.Action.DELETE_EMPTY_WORKSPACE,
            )
            lifecycle.reject_legacy_mutation(db)

            auth.require_recent_authentication(
                auth.require_session(db, token)
            )

            acl._check_version(
                access, body.expected_acl_version
            )

            current = core._get_workspace(
                db, workspace_id
            )

            if current["name"] != body.confirmation:
                raise core.WorkspaceConflict(
                    "Confirmação incorreta."
                )

            # Não apagar conteúdo ou membros em cascata.
            for table in (
                "pages",
                "tags",
                "projects",
                "conversations",
                "workspace_memberships",
            ):
                if db.execute(f"""
                    SELECT 1 FROM {table}
                    WHERE workspace_id=? LIMIT 1
                """, (workspace_id,)).fetchone():
                    raise core.WorkspaceConflict(
                        "Workspace não está vazio."
                    )

            acl._audit(
                db, access,
                "WORKSPACE_DELETED", workspace_id,
            )

            db.execute("""
                DELETE FROM workspaces WHERE id=?
            """, (workspace_id,))

            return {"status": "ok"}

    @app.get(
        "/api/v2/workspaces/{workspace_id}/pages"
    )
    def workspace_pages(
        workspace_id: str,
        request: Request,
        trashed: bool = False,
        tag_id: list[str] | None = Query(
            default=None, max_length=50
        ),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            acl.require_access(
                db, token, workspace_id,
                acl.Action.READ_TRASH
                if trashed
                else acl.Action.READ,
            )

            if trashed and tag_id:
                raise ValueError(
                    "Filtro indisponível na lixeira."
                )

            matching = None

            for tag in dict.fromkeys(tag_id or []):
                found = {
                    identifier
                    for identifier, _ in core.pages_with_tag(
                        db, workspace_id, tag
                    )
                }

                matching = (
                    found
                    if matching is None
                    else matching & found
                )

            return [
                {
                    "id": identifier,
                    "parent_id": parent,
                    "position": position,
                    "title": title,
                    "status": status,
                }
                for (
                    identifier, parent, position,
                    title, status,
                ) in core.list_pages(
                    db, workspace_id, trashed=trashed
                )
                if matching is None
                or identifier in matching
            ]

    @app.post(
        "/api/v2/workspaces/{workspace_id}/pages",
        status_code=201,
    )
    def create_page(
        workspace_id: str,
        body: PageCreate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with content_connection(
            request, transport, write=True
        ) as (db, token):
            return scope.create_page(
                db, token, workspace_id,
                body.title, body.content,
                parent=body.parent_id,
                project_id=body.project_id,
            )

    @app.get("/api/v2/pages/{page_id}")
    def page_details(
        page_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.READ,
            )

            return {
                **page,
                "acl_version": access.acl_version,
            }

    @app.patch("/api/v2/pages/{page_id}")
    def update_page(
        page_id: str,
        body: PageUpdate,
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

            knowledge.update_document(
                db, page_id, body.expected_revision,
                title=body.title,
                content=body.content,
                expected_generation=(
                    body.expected_generation
                ),
            )

            acl._audit(
                db, access, "PAGE_EDITED", page_id
            )

            return {
                **core.get_page(db, page_id),
                "acl_version": access.acl_version,
            }

    @app.post("/api/v2/pages/{page_id}/trash")
    def trash_page(
        page_id: str,
        body: PageVersion,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.TRASH_PAGE,
            )
            lifecycle.reject_legacy_mutation(db)

            _check_page_version(access, page, body)

            result = knowledge.set_document_status(
                db, page_id,
                body.expected_revision,
                "trashed",
                expected_generation=(
                    body.expected_generation
                ),
            )

            acl._audit(
                db, access, "PAGE_TRASHED", page_id
            )

            return result

    @app.get("/api/v2/pages/{page_id}/revisions")
    def page_revisions(
        page_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.READ_HISTORY,
            )

            # Todos os dados pertencem ao mesmo snapshot.
            return {
                "document_id": page_id,
                "workspace_id": access.workspace_id,
                "acl_version": access.acl_version,
                "revision": page["revision"],
                "generation": page["generation"],
                "items": knowledge.document_history(
                    db, page_id
                ),
            }

    @app.post(
        "/api/v2/pages/{page_id}/revisions/"
        "{revision}/restore"
    )
    def restore_revision(
        page_id: str,
        revision: int,
        body: RevisionRestore,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, page = _authorized_page(
                db, token, page_id,
                acl.Action.RESTORE_REVISION,
            )

            auth.require_recent_authentication(
                auth.require_session(db, token)
            )

            _check_page_version(access, page, body)

            if not 1 <= revision <= page["revision"]:
                raise ValueError("Revisão inválida.")

            count = db.execute("""
                SELECT count(*)
                FROM document_revisions
                WHERE document_id=? AND revision>?
            """, (page_id, revision)).fetchone()[0]

            if count != body.confirmed_delete_count:
                raise knowledge.RevisionConflict(
                    "Confirmação desatualizada."
                )

            knowledge.restore_revision(
                db,
                page_id,
                body.expected_revision,
                revision,
                expected_generation=(
                    body.expected_generation
                ),
                expected_target_created_at=(
                    body.expected_target_created_at
                ),
            )

            if revision < page["revision"]:
                acl._audit(
                    db, access,
                    "REVISION_RESTORED", page_id,
                )

            return {
                **core.get_page(db, page_id),
                "acl_version": access.acl_version,
            }

    @app.get(
        "/api/v2/workspaces/{workspace_id}/projects"
    )
    def projects(
        workspace_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            acl.require_access(
                db, token, workspace_id,
                acl.Action.READ,
            )

            return _records(db.execute("""
                SELECT *
                FROM projects
                WHERE workspace_id=?
                ORDER BY name, id
            """, (workspace_id,)))

    @app.post(
        "/api/v2/workspaces/{workspace_id}/projects",
        status_code=201,
    )
    def create_project(
        workspace_id: str,
        body: ProjectCreate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with content_connection(
            request, transport, write=True
        ) as (db, token):
            return scope.create_project(
                db, token, workspace_id,
                body.name, body.description,
            )

    @app.get("/api/v2/projects/{project_id}")
    def project_details(
        project_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            access, project = _authorized_project(
                db, token, project_id,
                acl.Action.READ,
            )

            pages = _records(db.execute("""
                SELECT d.id, d.title,
                       p.workspace_id, d.status
                FROM documents d
                JOIN pages p ON p.document_id=d.id
                WHERE d.project_id=?
                  AND p.workspace_id=?
                  AND d.status='active'
                ORDER BY d.title, d.id
            """, (
                project_id, access.workspace_id
            )))

            conversations = _records(db.execute("""
                SELECT c.id, c.title, c.created_at,
                       c.updated_at,
                       cp.created_at AS linked_at
                FROM conversation_projects cp
                JOIN conversations c
                    ON c.id=cp.conversation_id
                WHERE cp.project_id=?
                  AND c.workspace_id=?
                ORDER BY c.title, c.id
            """, (
                project_id, access.workspace_id
            )))

            return {
                "project": project,
                "acl_version": access.acl_version,
                "pages": pages,
                "conversations": conversations,
            }

    @app.patch("/api/v2/projects/{project_id}")
    def update_project(
        project_id: str,
        body: ProjectUpdate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):

            access, project = _authorized_project(
                db, token, project_id,
                acl.Action.MANAGE_PROJECTS,
            )

            if (
                body.expected_workspace_id
                != access.workspace_id
            ):
                raise knowledge.ProjectConflict(
                    "Workspace alterado."
                )

            acl._check_version(
                access, body.expected_acl_version
            )

            result = knowledge.update_project(
                db,
                project_id,
                name=body.name,
                description=body.description,
                status=body.status,
                expected_updated_at=(
                    body.expected_updated_at
                ),
            )

            acl._audit(
                db, access,
                "PROJECT_UPDATED", project_id,
            )

            return result

    from villaz_knowledge.api.knowledge_links_v2 import (
        register_management_routes,
    )

    register_management_routes(app, unit)

    from villaz_knowledge.api.search_v2 import (
        register_search_routes,
    )

    register_search_routes(app, unit)

    from villaz_knowledge.api.admin_v2 import (
        register_admin_routes,
    )

    register_admin_routes(app, path)

    from villaz_knowledge.api.sharing_v2 import (
        register_sharing_routes,
    )

    register_sharing_routes(app, path)

    from villaz_knowledge.api.lifecycle_v2 import register_lifecycle_routes

    register_lifecycle_routes(app, unit)

    return app
