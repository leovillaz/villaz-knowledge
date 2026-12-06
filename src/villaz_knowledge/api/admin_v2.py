"""API administrativa experimental CP04-A."""

from contextlib import contextmanager
from typing import Literal

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import Field, SecretStr

from villaz_knowledge import (
    account_management as accounts,
    auth_sessions as auth,
    identity,
)

from villaz_knowledge.auth import (
    MIN_PASSWORD,
    MAX_PASSWORD,
)

from villaz_knowledge.api.auth_v2 import (
    dev_transport,
    bound_read_token,
    csrf_token,
)

from villaz_knowledge.api.knowledge_v2 import (
    Body,
)


from villaz_knowledge.management_database import admin_database


class ProfileUpdate(Body):
    display_name: str = Field(
        min_length=1, max_length=200
    )
    email: str | None = Field(
        default=None, max_length=254
    )


class AccountCreate(ProfileUpdate):
    username: str = Field(
        min_length=3, max_length=64
    )
    password: SecretStr = Field(
        min_length=MIN_PASSWORD,
        max_length=MAX_PASSWORD,
    )
    global_role: Literal[
        "administrator", "member"
    ] = "member"


class AccountAccess(Body):
    global_role: Literal[
        "administrator", "member"
    ]
    status: Literal["active", "disabled"]
    expected_credential_version: int = Field(
        ge=1, strict=True
    )


class PasswordReset(Body):
    password: SecretStr = Field(
        min_length=MIN_PASSWORD,
        max_length=MAX_PASSWORD,
    )
    expected_credential_version: int = Field(
        ge=1, strict=True
    )


def register_admin_routes(app, path):

    @contextmanager
    def unit(request, transport, *, write=False):
        token = (
            csrf_token(request, transport)
            if write
            else bound_read_token(request, transport)
        )

        with admin_database(path) as db:
            with auth._transaction(db):
                auth.require_session(
                    db, token, renew=True
                )
                yield db, token

    async def conflict(request, exc):
        return JSONResponse(
            {"detail": "Operação administrativa conflitante."},
            status_code=409,
        )

    app.add_exception_handler(
        accounts.AccountConflict,
        conflict,
    )

    app.add_exception_handler(
        identity.IdentityConflict,
        conflict,
    )

    @app.get("/api/v2/admin/users")
    def users(
        request: Request,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return accounts.list_users(
                db, token, limit=limit, offset=offset
            )

    @app.post("/api/v2/admin/users", status_code=201)
    def create_user(
        body: AccountCreate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.create_account(
                db, token,
                username=body.username,
                display_name=body.display_name,
                email=body.email,
                global_role=body.global_role,
                password=body.password.get_secret_value(),
            )

    @app.patch("/api/v2/admin/users/{principal_id}")
    def change_access(
        principal_id: str,
        body: AccountAccess,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.change_account_access(
                db, token, principal_id,
                global_role=body.global_role,
                status=body.status,
                expected_version=(
                    body.expected_credential_version
                ),
            )

    @app.post(
        "/api/v2/admin/users/"
        "{principal_id}/reset-password"
    )
    def reset_password(
        principal_id: str,
        body: PasswordReset,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.reset_password(
                db, token, principal_id,
                password=body.password.get_secret_value(),
                expected_version=(
                    body.expected_credential_version
                ),
            )

    @app.get("/api/v2/admin/sessions")
    def admin_sessions(
        request: Request,
        principal_id: str | None = None,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return accounts.list_sessions(
                db, token,
                administrative=True,
                principal_id=principal_id,
                limit=limit,
                offset=offset,
            )

    @app.delete("/api/v2/admin/sessions/{session_id}")
    def admin_revoke_session(
        session_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.revoke_session(
                db, token, session_id,
                administrative=True,
            )

    @app.post(
        "/api/v2/admin/users/"
        "{principal_id}/revoke-sessions"
    )
    def admin_revoke_all(
        principal_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.revoke_account_sessions(
                db, token, principal_id
            )

    @app.get("/api/v2/admin/audit")
    def audit(
        request: Request,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63-1),
        result: Literal["success", "denied"] | None = None,
        action: str | None = Query(None, max_length=100),
        q: str | None = Query(None, max_length=200),
        since: int | None = Query(None, ge=0, le=2**63-1),
        until: int | None = Query(None, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return accounts.list_audit(
                db, token, limit=limit, offset=offset,
                result=result, action=action, q=q, since=since, until=until
            )

    @app.get("/api/v2/me/profile")
    def profile(
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return accounts.profile(db, token)

    @app.patch("/api/v2/me/profile")
    def update_profile(
        body: ProfileUpdate,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.update_profile(
                db, token,
                display_name=body.display_name,
                email=body.email,
            )

    @app.get("/api/v2/me/sessions")
    def my_sessions(
        request: Request,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63-1),
        transport=Depends(dev_transport),
    ):
        with unit(request, transport) as (db, token):
            return accounts.list_sessions(
                db, token, limit=limit, offset=offset
            )

    @app.delete("/api/v2/me/sessions/{session_id}")
    def my_revoke_session(
        session_id: str,
        request: Request,
        transport=Depends(dev_transport),
    ):
        with unit(
            request, transport, write=True
        ) as (db, token):
            return accounts.revoke_session(
                db, token, session_id
            )
