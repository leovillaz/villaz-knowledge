"""Projetos e acervo de conversas do VillaZ Knowledge."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Literal

from villaz_knowledge import core, knowledge, queries
from villaz_knowledge.api.write import (
    writable_database,
    require_dev_write,
    active_page,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Projetos e Conversas"],
    dependencies=[Depends(require_dev_write)],
)


class ProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(
        default=None, max_length=20000
    )


class ProjectStatus(BaseModel):
    status: Literal["active", "archived"]


class PageProject(BaseModel):
    project_id: str | None = None
    expected_revision: int = Field(ge=1)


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
def update_project(project_id: str, body: ProjectRequest):
    with writable_database() as db:
        return knowledge.update_project(
            db,
            project_id,
            name=body.name.strip(),
            description=body.description,
        )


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
        )

        return core.get_page(db, page_id)


@router.get("/conversations")
def conversations(
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    limit: int = Query(default=50, ge=1, le=100),
):
    with writable_database(snapshot=True) as db:
        total = db.execute(
            "SELECT count(*) FROM conversations"
        ).fetchone()[0]

        return {
            "total": total,
            "items": [
                {
                    "id": row[0],
                    "title": row[1],
                    "created_at": row[2],
                    "updated_at": row[3],
                }
                for row in db.execute("""
                    SELECT id, title, created_at, updated_at
                    FROM conversations
                    ORDER BY updated_at DESC, id
                    LIMIT ? OFFSET ?
                """, (limit, offset))
            ],
        }


@router.get("/conversations/search")
def search_conversations(
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=50, ge=1, le=100),
):
    with writable_database(snapshot=True) as db:
        try:
            rows = queries.search_messages(db, q, limit)
        except queries.InvalidSearch:
            raise HTTPException(
                422, "Consulta de pesquisa inválida."
            ) from None

        return [
            {
                "id": row[0],
                "title": row[1],
                "node_id": row[2],
                "excerpt": row[3],
            }
            for row in rows
        ]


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
