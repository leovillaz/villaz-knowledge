"""Operações de escrita do Knowledge Core em ambientes autorizados."""

import os
import sqlite3

from contextlib import contextmanager, closing
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from villaz_knowledge import core, knowledge
from villaz_knowledge.api.http import database_unavailable
from villaz_knowledge.domain_database import open_domain_database


DEV_ROOT = Path(
    "/mnt/DADOS/villaz-knowledge-environments/dev"
).resolve()


def dev_root():
    """Explicit absolute DEV directory; legacy default remains compatible."""
    configured = os.environ.get("VILLAZ_DEV_ROOT")
    if configured is None:
        return DEV_ROOT
    root = Path(configured)
    if not root.is_absolute() or root.is_symlink():
        raise HTTPException(403, "Diretório DEV inválido.")
    root = root.resolve(strict=True)
    if not root.is_dir() or root == Path(root.anchor):
        raise HTTPException(403, "Diretório DEV inválido.")
    return root


def require_management_environment():
    environment = os.environ.get("VILLAZ_ENV", "")
    if environment not in {"dev", "prd"}:
        raise HTTPException(403, "Operação indisponível neste ambiente.")
    return environment


router = APIRouter(
    prefix="/api/v1",
    tags=["Knowledge Core — Escrita"],
    dependencies=[Depends(require_management_environment)],
)


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class WorkspaceRename(WorkspaceCreate):
    expected_name: str


class WorkspaceDelete(BaseModel):
    confirmation: str


class PageCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(default="", max_length=2_000_000)
    parent_id: str | None = None


class PageUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=2_000_000)
    expected_revision: int = Field(ge=1)
    expected_generation: int | None = Field(
        default=None, ge=1, strict=True
    )


class RevisionRequest(BaseModel):
    expected_revision: int = Field(ge=1)
    expected_generation: int | None = Field(
        default=None, ge=1, strict=True
    )


class RevisionRestoreRequest(RevisionRequest):
    expected_target_created_at: str | None = Field(
        default=None, min_length=1, max_length=100
    )


@contextmanager
def writable_database(*, snapshot=False):
    environment = require_management_environment()
    try:
        path = Path(os.environ["VILLAZ_DATABASE"]).resolve(strict=True)

        root = dev_root()
        if environment == "dev":
            authorized_prd = os.environ.get("VILLAZ_PRD_DATABASE")
            if authorized_prd:
                prd = Path(authorized_prd).resolve()
                if path == prd or (prd.exists() and path.samefile(prd)):
                    raise HTTPException(403, "Banco PRD não autorizado em DEV.")
            if not path.is_relative_to(root):
                raise HTTPException(403, "Banco fora do ambiente DEV.")
        else:
            authorized = Path(os.environ.get("VILLAZ_PRD_DATABASE", ""))
            if (not authorized.is_absolute() or path.is_relative_to(root)
                    or path != authorized.resolve(strict=True)):
                raise HTTPException(403, "Banco não autorizado para a API em PRD.")

        connection = open_domain_database(path)

    except HTTPException:
        raise
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error) as exc:
        raise database_unavailable(exc, "Banco do Knowledge Core indisponível.") from None

    with closing(connection) as db:
        try:
            if snapshot:
                db.execute("BEGIN")
            yield db

        except core.DuplicateWorkspace:
            db.rollback()
            raise HTTPException(
                409, "Já existe um workspace com esse nome."
            ) from None

        except core.WorkspaceConflict as exc:
            db.rollback()
            raise HTTPException(409, str(exc)) from None

        except knowledge.DuplicateAssociation:
            db.rollback()
            raise HTTPException(409, "O vínculo já existe.") from None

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

        except sqlite3.IntegrityError as exc:
            db.rollback()
            duplicate = exc.sqlite_errorcode in {
                sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_UNIQUE,
            }
            if duplicate:
                raise HTTPException(409, "O registro ou vínculo já existe.") from None
            raise HTTPException(
                422, "Operação incompatível com as regras do Knowledge Core."
            ) from None

        except (ValueError, OverflowError):
            db.rollback()
            raise HTTPException(
                422, "Operação incompatível com as regras do Knowledge Core."
            ) from None

        except sqlite3.Error as exc:
            db.rollback()
            raise database_unavailable(exc, "Não foi possível concluir a operação no banco.") from None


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


@router.patch("/workspaces/{workspace_id}")
def rename_workspace(workspace_id: str, body: WorkspaceRename):
    with writable_database() as db:
        return core.rename_workspace(db, workspace_id, body.name, expected_name=body.expected_name)


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(workspace_id: str, body: WorkspaceDelete):
    with writable_database() as db:
        core.delete_workspace(db, workspace_id, confirmation=body.confirmation)
        return {"status": "ok"}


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
    with writable_database() as db, core._write(db):
        active_page(db, page_id)

        knowledge.update_document(
            db,
            page_id,
            body.expected_revision,
            title=body.title,
            content=body.content,
            expected_generation=body.expected_generation,
        )

        return core.get_page(db, page_id)


@router.post("/pages/{page_id}/trash")
def trash_page(page_id: str, body: RevisionRequest):
    with writable_database() as db, core._write(db):
        active_page(db, page_id)

        return knowledge.set_document_status(
            db,
            page_id,
            body.expected_revision,
            "trashed",
            expected_generation=body.expected_generation,
        )


@router.post("/pages/{page_id}/revisions/{revision}/restore")
def restore_revision(
    page_id: str,
    revision: int,
    body: RevisionRestoreRequest,
):
    with writable_database() as db, core._write(db):
        page = active_page(db, page_id)

        if (
            "generation" in page
            and body.expected_target_created_at is None
        ):
            raise HTTPException(
                422, "Identificacao da revisao de destino obrigatoria."
            )

        knowledge.restore_revision(
            db,
            page_id,
            body.expected_revision,
            revision,
            expected_generation=body.expected_generation,
            expected_target_created_at=body.expected_target_created_at,
        )

        return core.get_page(db, page_id)
