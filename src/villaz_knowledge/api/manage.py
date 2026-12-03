"""Gerenciamento de páginas do Knowledge Core."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from villaz_knowledge import core, knowledge
from villaz_knowledge.api.write import (
    writable_database,
    require_management_environment,
    active_page,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Knowledge Core — Gerenciamento"],
    dependencies=[Depends(require_management_environment)],
)


class MoveRequest(BaseModel):
    parent_id: str | None = None
    position: int = Field(ge=0)
    expected_workspace_id: str
    expected_parent_id: str | None
    expected_position: int = Field(ge=0)


class TransferRequest(BaseModel):
    workspace_id: str
    expected_workspace_id: str
    expected_parent_id: str | None
    expected_position: int = Field(ge=0)


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class RestoreRequest(BaseModel):
    expected_revision: int = Field(ge=1)
    expected_generation: int | None = Field(
        default=None, ge=1, strict=True
    )
    parent_id: str | None = None


@router.get("/workspaces/{workspace_id}/management")
def workspace_management(workspace_id: str):
    with writable_database(snapshot=True) as db:
        if db.execute(
            "SELECT 1 FROM workspaces WHERE id=?",
            (workspace_id,),
        ).fetchone() is None:
            raise HTTPException(404, "Workspace não encontrado.")

        nodes = []

        for trashed in (False, True):
            for identifier, parent, position, title, status in (
                core.list_pages(db, workspace_id, trashed=trashed)
            ):
                current = core.get_page(db, identifier)
                nodes.append({
                    "id": identifier,
                    "parent_id": parent,
                    "position": position,
                    "title": title,
                    "status": status,
                    "revision": current["revision"],
                    **({"generation": current["generation"]}
                       if "generation" in current else {}),
                })

        return {
            "pages": nodes,
            "tags": [
                {"id": identifier, "name": name}
                for identifier, name in
                core.list_tags(db, workspace_id)
            ],
        }


@router.post("/pages/{page_id}/move")
def move_page(page_id: str, body: MoveRequest):
    with writable_database() as db:
        try:
            return core.move_page(
                db, page_id, body.parent_id, body.position,
                expected_location=(body.expected_workspace_id, body.expected_parent_id, body.expected_position),
            )
        except knowledge.RevisionConflict:
            raise HTTPException(409, "A localização da página mudou. Recarregue a árvore.") from None


@router.post("/pages/{page_id}/transfer")
def transfer_page(page_id: str, body: TransferRequest):
    with writable_database() as db:
        return core.transfer_page(db, page_id, body.workspace_id, expected_location=(
            body.expected_workspace_id, body.expected_parent_id, body.expected_position,
        ))


@router.post("/workspaces/{workspace_id}/tags", status_code=201)
def create_tag(workspace_id: str, body: TagCreate):
    with writable_database() as db:
        identifier = core.create_tag(
            db, workspace_id, body.name
        )

        return {
            "id": identifier,
            "name": dict(
                core.list_tags(db, workspace_id)
            )[identifier],
        }


@router.post("/pages/{page_id}/tags/{tag_id}")
def link_tag(page_id: str, tag_id: str):
    with writable_database() as db, core._write(db):
        active_page(db, page_id)
        core.link_tag(db, page_id, tag_id)
        return {"status": "ok"}


@router.delete("/pages/{page_id}/tags/{tag_id}")
def unlink_tag(page_id: str, tag_id: str):
    with writable_database() as db, core._write(db):
        active_page(db, page_id)
        core.unlink_tag(db, page_id, tag_id)
        return {"status": "ok"}


@router.post("/pages/{page_id}/references/{target_id}")
def link_reference(page_id: str, target_id: str):
    with writable_database() as db:
        core.link_reference(db, page_id, target_id)
        return {"status": "ok"}


@router.delete("/pages/{page_id}/references/{target_id}")
def unlink_reference(page_id: str, target_id: str):
    with writable_database() as db, core._write(db):
        active_page(db, page_id)
        core.unlink_reference(db, page_id, target_id)
        return {"status": "ok"}


@router.post("/pages/{page_id}/restore")
def restore_page(page_id: str, body: RestoreRequest):
    parent = body.parent_id if "parent_id" in body.model_fields_set else knowledge._UNSET
    with writable_database() as db:
        return core.restore_page(
            db, page_id, body.expected_revision,
            parent=parent,
            expected_generation=body.expected_generation
        )
