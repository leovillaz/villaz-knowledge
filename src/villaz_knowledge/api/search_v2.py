"""Endpoints de pesquisa e importação do CP03-D1."""

from typing import Literal

from fastapi import (
    Depends, HTTPException,
    Query, Request,
)

from starlette.concurrency import run_in_threadpool

from villaz_knowledge import (
    authorization as acl,
    workspace_search as search,
)

from villaz_knowledge.api.auth_v2 import (
    dev_transport,
)


def register_search_routes(app, unit):

    @app.get("/api/v2/workspaces/{workspace_id}/search")
    def search_pages(
        workspace_id: str,
        request: Request,
        q: str = Query(min_length=1, max_length=500),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return search.search_pages(
                db, token, workspace_id, q,
                limit=limit, offset=offset,
            )

    @app.get(
        "/api/v2/workspaces/"
        "{workspace_id}/conversations/search"
    )
    def search_messages(
        workspace_id: str,
        request: Request,
        q: str = Query(min_length=1, max_length=500),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return search.search_messages(
                db, token, workspace_id, q,
                limit=limit, offset=offset,
            )

    @app.get(
        "/api/v2/workspaces/"
        "{workspace_id}/conversations"
    )
    def conversation_catalog(
        workspace_id: str,
        request: Request,
        q: str = Query(default="", max_length=500),
        mode: Literal["title", "content"] = "title",
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=2**63-1),
        exclude_page_id: str | None = None,
        exclude_project_id: str | None = None,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return search.conversation_catalog(
                db, token, workspace_id,
                query=q,
                mode=mode,
                offset=offset,
                limit=limit,
                exclude_page=exclude_page_id,
                exclude_project=exclude_project_id,
            )

    @app.post(
        "/api/v2/workspaces/"
        "{workspace_id}/conversations/import"
    )
    async def import_conversations(
        workspace_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        content_type = (
            request.headers.get("content-type", "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )

        if content_type != "application/json":
            raise HTTPException(
                415, "Formato não suportado."
            )

        payload = await request.body()

        def execute():
            with unit(
                request, transport, write=True
            ) as (db, token):

                acl.require_access(
                    db, token, workspace_id,
                    acl.Action.IMPORT_CONVERSATIONS,
                )

                records = search.parse_import_payload(
                    payload
                )

                return search.import_chatgpt(
                    db, token, workspace_id,
                    records,
                )

        # SQLite e processamento JSON não bloqueiam
        # diretamente o event loop do servidor ASGI.
        return await run_in_threadpool(execute)
