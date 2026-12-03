"""Projetos e acervo de conversas do VillaZ Knowledge."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Literal

from villaz_knowledge import core, knowledge, queries
from villaz_knowledge.api.write import (
    writable_database,
    require_management_environment,
    active_page,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Projetos e Conversas"],
    dependencies=[Depends(require_management_environment)],
)


class ProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(
        default=None, max_length=20000
    )


class ProjectUpdate(ProjectRequest):
    expected_updated_at: str


class ProjectStatus(BaseModel):
    status: Literal["active", "archived"]


class PageProject(BaseModel):
    project_id: str | None = None
    expected_revision: int = Field(ge=1)
    expected_generation: int | None = Field(
        default=None, ge=1, strict=True
    )


@router.get("/projects")
def projects():
    with writable_database(snapshot=True) as db:
        return knowledge.list_projects(db)


@router.post("/projects", status_code=201)
def create_project(body: ProjectRequest):
    with writable_database() as db:
        return knowledge.create_project(
            db, body.name.strip(), body.description
        )


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: ProjectUpdate):
    with writable_database() as db:
        try:
            return knowledge.update_project(
                db,
                project_id,
                name=body.name.strip(),
                description=body.description,
                expected_updated_at=body.expected_updated_at,
            )
        except knowledge.ProjectConflict as exc:
            raise HTTPException(409, str(exc)) from None


@router.post("/projects/{project_id}/status")
def project_status(project_id: str, body: ProjectStatus):
    with writable_database() as db:
        return knowledge.set_project_status(
            db, project_id, body.status
        )


@router.get("/projects/{project_id}")
def project_details(project_id: str):
    with writable_database(snapshot=True) as db:
        return {
            "project": knowledge.get_project(
                db, project_id
            ),
            "conversations": (
                knowledge.list_project_conversations(
                    db, project_id
                )
            ),
            "pages": [
                {
                    "id": row[0],
                    "title": row[1],
                    "workspace_id": row[2],
                    "status": row[3],
                }
                for row in db.execute("""
                    SELECT d.id, d.title,
                           p.workspace_id, d.status
                    FROM documents d
                    JOIN pages p ON p.document_id=d.id
                    WHERE d.project_id=?
                    ORDER BY d.title, d.id
                """, (project_id,))
            ],
        }


@router.patch("/pages/{page_id}/project")
def page_project(page_id: str, body: PageProject):
    with writable_database() as db, core._write(db):
        page = active_page(db, page_id)
        if body.project_id is not None:
            knowledge.get_project(db, body.project_id)

        knowledge.update_document(
            db,
            page_id,
            body.expected_revision,
            title=page["title"],
            content=page["content"],
            project_id=body.project_id,
            expected_generation=body.expected_generation,
        )

        return core.get_page(db, page_id)


@router.get("/conversations")
def conversations(
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    q: str = Query(default="", max_length=500),
    mode: Literal["title", "content"] = "title",
    contract: Literal["catalog-v1"] | None = None,
    exclude_page_id: str | None = None,
    exclude_project_id: str | None = None,
):
    with writable_database(snapshot=True) as db:
        if exclude_page_id is not None:
            active_page(db, exclude_page_id)
        if exclude_project_id is not None:
            knowledge.get_project(db, exclude_project_id)
        try:
            total, rows = queries.conversation_catalog(
                db, query=q.strip(), mode=mode, offset=offset, limit=limit,
                exclude_page=exclude_page_id, exclude_project=exclude_project_id,
            )
        except queries.InvalidSearch:
            raise HTTPException(422, "Consulta de pesquisa inválida.") from None
        return {
            **({"contract": contract} if contract else {}),
            "total": total,
            "items": [
                {"id": identifier, "title": title, "created_at": created, "updated_at": updated}
                for identifier, title, created, updated in rows
            ],
        }


@router.get("/conversations/search")
def search_conversations(
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    paginated: bool = False,
):
    with writable_database(snapshot=True) as db:
        try:
            items = [
                {"id": identifier, "title": title, "node_id": node, "excerpt": excerpt}
                for identifier, title, node, excerpt in queries.search_messages(db, q, limit, offset=offset)
            ]
            if paginated:
                return {"total": queries.message_match_count(db, q), "items": items}
            return items
        except queries.InvalidSearch:
            raise HTTPException(422, "Consulta de pesquisa inválida.") from None


@router.get("/conversations/{conversation_id}")
def conversation_details(conversation_id: str):
    with writable_database(snapshot=True) as db:
        db.row_factory = __import__("sqlite3").Row

        title, paths, current = queries.conversation_paths(
            db, conversation_id
        )

        return {
            "id": conversation_id,
            "title": title,
            "current_path": current,
            "paths": [
                [dict(message) for message in path]
                for path in paths
            ],
            "projects": knowledge.list_conversation_projects(
                db, conversation_id
            ),
        }


@router.post(
    "/projects/{project_id}/conversations/{conversation_id}"
)
def link_project(project_id: str, conversation_id: str):
    with writable_database() as db:
        return knowledge.link_conversation_project(
            db, conversation_id, project_id
        )


@router.delete(
    "/projects/{project_id}/conversations/{conversation_id}"
)
def unlink_project(project_id: str, conversation_id: str):
    with writable_database() as db:
        knowledge.unlink_conversation_project(
            db, conversation_id, project_id
        )
        return {"status": "ok"}


@router.post(
    "/pages/{page_id}/conversations/{conversation_id}"
)
def link_source(page_id: str, conversation_id: str):
    with writable_database() as db:
        core.link_conversation(db, page_id, conversation_id)
        return {"status": "ok"}


@router.delete(
    "/pages/{page_id}/conversations/{conversation_id}"
)
def unlink_source(page_id: str, conversation_id: str):
    with writable_database() as db, core._write(db):
        active_page(db, page_id)
        core.unlink_conversation(db, page_id, conversation_id)
        return {"status": "ok"}
