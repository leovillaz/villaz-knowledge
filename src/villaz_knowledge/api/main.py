"""API REST v1 do Knowledge Core."""

import os
import sqlite3

from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from villaz_knowledge import core, knowledge
from villaz_knowledge.api.auth import require_session, require_transport
from villaz_knowledge.api.http import LOGIN_PATH, HttpProtection, database_unavailable
from villaz_knowledge.api.auth import router as auth_router
from villaz_knowledge.api.library import router as library_router
from villaz_knowledge.api.manage import router as manage_router
from villaz_knowledge.api.write import router as write_router
from villaz_knowledge.database import SCHEMA_VERSION
from villaz_knowledge.queries import InvalidSearch, search_pages


@contextmanager
def database():
    configured = os.environ.get("VILLAZ_DATABASE")

    if not configured:
        raise HTTPException(
            status_code=503,
            detail="Banco de dados não configurado.",
        )

    try:
        path = Path(configured).expanduser().resolve(strict=True)

        connection = sqlite3.connect(
            path.as_uri() + "?mode=ro",
            uri=True,
            timeout=5,
        )
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise database_unavailable(exc, "Banco de dados indisponível.") from None

    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA query_only=ON")

        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if version != SCHEMA_VERSION:
            raise HTTPException(
                status_code=503,
                detail="Versão de banco incompatível.",
            )

        connection.execute("BEGIN")
        yield connection

    except sqlite3.Error as exc:
        raise database_unavailable(exc, "Banco de dados indisponível.") from None
    finally:
        connection.close()


def require_page(connection, page_id):
    try:
        page = core.get_page(connection, page_id)
    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Página não encontrada.",
        ) from None

    if page["status"] != "active":
        raise HTTPException(
            status_code=404,
            detail="Página não encontrada.",
        )

    return page


def require_workspace(connection, workspace_id):
    exists = connection.execute(
        "SELECT 1 FROM workspaces WHERE id=?",
        (workspace_id,),
    ).fetchone()

    if exists is None:
        raise HTTPException(
            status_code=404,
            detail="Workspace não encontrado.",
        )


app = FastAPI(
    title="VillaZ Knowledge API",
    description="API REST do Knowledge Core",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    redirect_slashes=False,
)


app.add_middleware(HttpProtection)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, _exc: RequestValidationError):
    detail = ("Dados de login inválidos." if request.scope["path"] == LOGIN_PATH
              else "Dados da requisição inválidos.")
    return JSONResponse({"detail": detail}, status_code=422)


@app.get("/api/v1/health", dependencies=[Depends(require_transport)])
def health():
    return {"status": "ok"}


knowledge_router = APIRouter(dependencies=[Depends(require_session)])


@knowledge_router.get("/api/v1/workspaces")
def workspaces():
    with database() as connection:
        return [
            {"id": identifier, "name": name}
            for identifier, name
            in core.list_workspaces(connection)
        ]


@knowledge_router.get("/api/v1/workspaces/{workspace_id}/tags")
def workspace_tags(workspace_id: str):
    with database() as connection:
        require_workspace(connection, workspace_id)
        return [{"id": identifier, "name": name}
                for identifier, name in core.list_tags(connection, workspace_id)]


@knowledge_router.get("/api/v1/workspaces/{workspace_id}/pages")
def workspace_pages(
    workspace_id: str,
    tag_id: Annotated[list[str] | None, Query(max_length=50)] = None,
):
    with database() as connection:
        require_workspace(connection, workspace_id)
        matching = None
        for tag in dict.fromkeys(tag_id or []):
            tagged = {identifier for identifier, _ in core.pages_with_tag(connection, workspace_id, tag)}
            matching = tagged if matching is None else matching & tagged
            if not matching:
                return []
        return [
            {
                "id": identifier,
                "parent_id": parent,
                "position": position,
                "title": title,
                "status": status,
            }
            for identifier, parent, position, title, status
            in core.list_pages(connection, workspace_id)
            if matching is None or identifier in matching
        ]


@knowledge_router.get("/api/v1/pages/{page_id}")
def page_details(page_id: str):
    with database() as connection:
        return require_page(connection, page_id)


@knowledge_router.get("/api/v1/pages/{page_id}/tags")
def page_tags(page_id: str):
    with database() as connection:
        page = require_page(connection, page_id)

        return [
            {"id": identifier, "name": name}
            for identifier, name in core.list_tags(
                connection,
                page["workspace_id"],
                page_id,
            )
        ]


@knowledge_router.get("/api/v1/pages/{page_id}/references")
def page_references(page_id: str):
    with database() as connection:
        require_page(connection, page_id)

        return {
            "references": [
                {"id": identifier, "title": title}
                for identifier, title
                in core.references(connection, page_id)
            ],
            "backlinks": [
                {"id": identifier, "title": title}
                for identifier, title
                in core.references(
                    connection,
                    page_id,
                    backlinks=True,
                )
            ],
        }


@knowledge_router.get("/api/v1/pages/{page_id}/revisions")
def page_revisions(page_id: str):
    with database() as connection:
        require_page(connection, page_id)
        return knowledge.document_history(
            connection, page_id
        )


@knowledge_router.get("/api/v1/pages/{page_id}/conversations")
def page_conversations(page_id: str):
    with database() as connection:
        require_page(connection, page_id)

        return [
            {"id": identifier, "title": title}
            for identifier, title
            in core.conversations(connection, page_id)
        ]


@knowledge_router.get("/api/v1/search")
def search(
    workspace_id: str,
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=50, ge=1, le=100),
):
    with database() as connection:
        require_workspace(connection, workspace_id)

        try:
            rows = search_pages(
                connection, workspace_id, q, limit
            )
        except InvalidSearch:
            raise HTTPException(
                status_code=422,
                detail="Consulta de pesquisa inválida.",
            ) from None

        return [
            {
                "id": row[0],
                "title": row[1],
                "excerpt": row[2],
            }
            for row in rows
        ]


knowledge_router.include_router(write_router)
knowledge_router.include_router(manage_router)
knowledge_router.include_router(library_router)
app.include_router(knowledge_router)
app.include_router(auth_router)
