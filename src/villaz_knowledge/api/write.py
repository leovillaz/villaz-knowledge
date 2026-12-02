"""Operações de escrita do Knowledge Core em DEV."""

import os
import sqlite3

from contextlib import contextmanager, closing
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from villaz_knowledge import core, knowledge
from villaz_knowledge.web_knowledge import open_domain_database


DEV_ROOT = Path(
    "/mnt/DADOS/villaz-knowledge-environments/dev"
).resolve()


def require_dev_write(request: Request):
    if os.environ.get("VILLAZ_ENV") != "dev":
        raise HTTPException(403, "Escrita indisponível neste ambiente.")

    if request.headers.get("X-VillaZ-Write") != "1":
        raise HTTPException(403, "Cabeçalho de escrita obrigatório.")

    origin = request.headers.get("origin")

    allowed = {
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    }

    if origin is not None and origin not in allowed:
        raise HTTPException(403, "Origem não autorizada.")


router = APIRouter(
    prefix="/api/v1",
    tags=["Knowledge Core — Escrita"],
    dependencies=[Depends(require_dev_write)],
)


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class PageCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(default="", max_length=2_000_000)
    parent_id: str | None = None


class PageUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=2_000_000)
    expected_revision: int = Field(ge=1)


class RevisionRequest(BaseModel):
    expected_revision: int = Field(ge=1)


@contextmanager
def writable_database():
    try:
        path = Path(
            os.environ["VILLAZ_DATABASE"]
        ).resolve(strict=True)

        if not path.is_relative_to(DEV_ROOT):
            raise HTTPException(403, "Banco fora do ambiente DEV.")

        connection = open_domain_database(path)

    except HTTPException:
        raise
    except (OSError, ValueError, KeyError, sqlite3.Error):
        raise HTTPException(
            503, "Banco DEV indisponível."
        ) from None

    with closing(connection) as db:
        try:
            yield db

        except core.DuplicateWorkspace:
            db.rollback()
            raise HTTPException(
                409, "Já existe um workspace com esse nome."
            ) from None

        except knowledge.RevisionConflict:
            db.rollback()
            raise HTTPException(
                409,
                "A página foi alterada. Preserve seu texto e recarregue a revisão.",
            ) from None

        except LookupError:
            db.rollback()
            raise HTTPException(
                404, "Registro não encontrado."
            ) from None

        except (ValueError, sqlite3.IntegrityError):
            db.rollback()
            raise HTTPException(
                422, "Operação incompatível com as regras do Knowledge Core."
            ) from None

        except sqlite3.Error:
            db.rollback()
            raise HTTPException(
                503, "Não foi possível concluir a operação no banco."
            ) from None


def active_page(db, page_id):
    page = core.get_page(db, page_id)

    if page["status"] != "active":
        raise HTTPException(409, "A página está na lixeira.")

    return page


@router.post("/workspaces", status_code=201)
def create_workspace(body: WorkspaceCreate):
    with writable_database() as db:
        identifier = core.create_workspace(db, body.name)

        return {
            "id": identifier,
            "name": dict(core.list_workspaces(db))[identifier],
        }


@router.post("/workspaces/{workspace_id}/pages", status_code=201)
def create_page(workspace_id: str, body: PageCreate):
    with writable_database() as db:
        return core.create_page(
            db,
            workspace_id,
            body.title,
            body.content,
            parent=body.parent_id,
        )


@router.patch("/pages/{page_id}")
def update_page(page_id: str, body: PageUpdate):
    with writable_database() as db:
        active_page(db, page_id)

        knowledge.update_document(
            db,
            page_id,
            body.expected_revision,
            title=body.title,
            content=body.content,
        )

        return core.get_page(db, page_id)


@router.post("/pages/{page_id}/trash")
def trash_page(page_id: str, body: RevisionRequest):
    with writable_database() as db:
        active_page(db, page_id)

        return knowledge.set_document_status(
            db,
            page_id,
            body.expected_revision,
            "trashed",
        )


@router.post("/pages/{page_id}/revisions/{revision}/restore")
def restore_revision(
    page_id: str,
    revision: int,
    body: RevisionRequest,
):
    with writable_database() as db:
        active_page(db, page_id)

        knowledge.restore_revision(
            db,
            page_id,
            body.expected_revision,
            revision,
        )

        return core.get_page(db, page_id)
