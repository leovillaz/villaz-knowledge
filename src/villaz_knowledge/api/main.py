"""API REST v1 do Knowledge Core."""

import os
import sqlite3

from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

from villaz_knowledge import core, knowledge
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
    except (OSError, RuntimeError, sqlite3.Error):
        raise HTTPException(
            status_code=503,
            detail="Banco de dados indisponível.",
        ) from None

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

        yield connection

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
)


@app.get("/api/v1/health")
def health():
    with database() as connection:
        connection.execute(
            "SELECT 1 FROM workspaces LIMIT 1"
        ).fetchone()

        environment = os.environ.get(
            "VILLAZ_ENV", ""
        ).strip().lower()

        if environment not in {"dev", "stg", "prd"}:
            environment = "unknown"

        return {
            "status": "ok",
            "application": "VillaZ Knowledge",
            "api_version": "v1",
            "schema_version": SCHEMA_VERSION,
            "environment": environment,
        }


@app.get("/api/v1/workspaces")
def workspaces():
    with database() as connection:
        return [
            {"id": identifier, "name": name}
            for identifier, name
            in core.list_workspaces(connection)
        ]


@app.get("/api/v1/workspaces/{workspace_id}/pages")
def workspace_pages(workspace_id: str):
    with database() as connection:
        require_workspace(connection, workspace_id)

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
        ]


@app.get("/api/v1/pages/{page_id}")
def page_details(page_id: str):
    with database() as connection:
        return require_page(connection, page_id)


@app.get("/api/v1/pages/{page_id}/tags")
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


@app.get("/api/v1/pages/{page_id}/references")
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


@app.get("/api/v1/pages/{page_id}/revisions")
def page_revisions(page_id: str):
    with database() as connection:
        require_page(connection, page_id)
        return knowledge.document_history(
            connection, page_id
        )


@app.get("/api/v1/pages/{page_id}/conversations")
def page_conversations(page_id: str):
    with database() as connection:
        require_page(connection, page_id)

        return [
            {"id": identifier, "title": title}
            for identifier, title
            in core.conversations(connection, page_id)
        ]


@app.get("/api/v1/search")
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


from villaz_knowledge.api.write import router as write_router

app.include_router(write_router)


from villaz_knowledge.api.manage import router as manage_router

app.include_router(manage_router)


from villaz_knowledge.api.library import router as library_router

app.include_router(library_router)
