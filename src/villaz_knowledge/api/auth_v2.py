"""API experimental de identidade.

Factory de homologação CP02.
Não monta rotas de conhecimento nem aplicação PRD.
"""

import secrets
import sqlite3

from fastapi import (
    FastAPI, Depends, HTTPException,
    Request, Response,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge.auth import MAX_PASSWORD
from villaz_knowledge.identity import get_user
from villaz_knowledge.identity_candidate import (
    CandidateError,
    candidate_database,
)
from villaz_knowledge.api.auth import (
    require_transport,
    require_origin,
)
from villaz_knowledge.api.http import (
    HttpProtection,
    database_unavailable,
)


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(
        min_length=1, max_length=MAX_PASSWORD
    )


class ReauthenticationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(
        min_length=1, max_length=MAX_PASSWORD
    )


class PasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr = Field(
        min_length=1, max_length=MAX_PASSWORD
    )
    new_password: SecretStr = Field(
        min_length=12, max_length=MAX_PASSWORD
    )


def dev_transport(
    transport=Depends(require_transport),
):
    if transport.environment != "dev":
        raise HTTPException(
            403, "API experimental exclusiva de DEV."
        )

    return transport


def cookie_name(transport):
    return (
        "__Host-villaz_v2_session"
        if transport.secure
        else "villaz_v2_dev_session"
    )


def get_token(request, transport):
    token = request.cookies.get(
        cookie_name(transport), ""
    )

    if not auth.TOKEN_PATTERN.fullmatch(token):
        raise auth.AuthenticationDenied(
            "Sessão inválida."
        )

    return token


def bound_read_token(request, transport):
    """Vincula uma leitura à sessão esperada pelo cliente.

    Evita que uma aba antiga utilize inadvertidamente
    o cookie de outra identidade autenticada.
    """

    token = get_token(request, transport)

    submitted = request.headers.getlist(
        "X-VillaZ-CSRF"
    )

    if (
        len(submitted) != 1
        or not submitted[0].isascii()
        or not secrets.compare_digest(
            submitted[0], auth._csrf(token)
        )
    ):
        raise auth.AuthenticationDenied(
            "Sessão alterada."
        )

    return token


def csrf_token(request, transport):
    require_origin(request, transport)

    token = get_token(request, transport)

    submitted = request.headers.getlist(
        "X-VillaZ-CSRF"
    )

    if (
        len(submitted) != 1
        or not submitted[0].isascii()
        or not secrets.compare_digest(
            submitted[0], auth._csrf(token)
        )
    ):
        raise HTTPException(
            403,
            "Token CSRF inválido.",
            headers={
                "X-VillaZ-Auth-Error": "csrf",
            },
        )

    return token


def client_origin(request):
    if request.client is None:
        raise HTTPException(
            403, "Origem indisponível."
        )

    # Não lê X-Forwarded-For diretamente.
    # A camada ASGI deverá confiar apenas
    # em proxies explicitamente autorizados.
    return request.client.host


def session_data(context):
    return {
        "principal_id": context.principal_id,
        "global_role": context.global_role,
        "must_change_password": (
            context.must_change_password
        ),
        "absolute_expires": (
            context.absolute_expires
        ),
        "idle_expires": context.idle_expires,
        "csrf_token": context.csrf_token,
    }


def clear_cookie(response, transport):
    response.delete_cookie(
        cookie_name(transport),
        path="/",
        httponly=True,
        secure=transport.secure,
        samesite="strict",
    )


def create_auth_test_app(
    path, *, open_db=candidate_database, production=False,
):
    with open_db(path):
        pass

    app = FastAPI(
        title="VillaZ Knowledge API v2" if production else "VillaZ Identity — CP02",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )

    from villaz_knowledge.api.audit_v2 import AuditRequests

    app.add_middleware(HttpProtection)
    app.add_middleware(AuditRequests, path=path, open_db=open_db,
                       allow_prd=production)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(
            {"detail": "Dados inválidos."},
            status_code=422,
        )

    @app.exception_handler(auth.AuthenticationDenied)
    async def authentication_error(request, exc):

        if isinstance(exc, auth.RateLimited):
            return JSONResponse(
                {"detail": "Muitas tentativas."},
                status_code=429,
                headers={
                    "Retry-After": str(exc.retry_after)
                },
            )

        if isinstance(exc, auth.PasswordChangeRequired):
            return JSONResponse(
                {"detail": "Altere a senha."},
                status_code=403,
            )

        if isinstance(
            exc, auth.RecentAuthenticationRequired
        ):
            return JSONResponse(
                {"detail": "Reautenticação obrigatória."},
                status_code=403,
            )

        return JSONResponse(
            {"detail": "Credenciais ou sessão inválidas."},
            status_code=401,
        )

    @app.exception_handler(RuntimeError)
    async def unavailable(request, exc):
        return JSONResponse(
            {"detail": "Autenticação indisponível."},
            status_code=503,
        )

    @app.exception_handler(sqlite3.Error)
    async def database_error(request, exc):
        error = database_unavailable(
            exc, "Banco indisponível."
        )

        return JSONResponse(
            {"detail": error.detail},
            status_code=error.status_code,
            headers=error.headers,
        )

    @app.exception_handler(ValueError)
    async def invalid_data(request, exc):
        return JSONResponse(
            {"detail": "Operação inválida."},
            status_code=422,
        )

    @app.post("/api/v2/auth/login")
    def login(
        body: LoginBody,
        request: Request,
        response: Response,
        transport=Depends(dev_transport),
    ):
        require_origin(request, transport)

        previous = request.cookies.get(
            cookie_name(transport)
        )

        with open_db(path) as db:
            result = auth.login(
                db,
                body.username,
                body.password.get_secret_value(),
                origin=client_origin(request),
                previous_token=previous,
            )

        response.set_cookie(
            cookie_name(transport),
            result.token,
            max_age=auth.ABSOLUTE_SECONDS,
            path="/",
            httponly=True,
            secure=transport.secure,
            samesite="strict",
        )

        return session_data(result.session)

    @app.get("/api/v2/auth/session")
    def session_info(
        request: Request,
        transport=Depends(dev_transport),
    ):
        token = (
            bound_read_token(request, transport)
            if request.headers.getlist("X-VillaZ-CSRF")
            else get_token(request, transport)
        )

        with open_db(path) as db:
            # Bootstrap and focus checks are passive: only actual knowledge
            # or account activity renews inactivity, not window focus.
            db.execute("BEGIN")
            with db:
                context = auth.require_session(
                    db,
                    token,
                    allow_restricted=True,
                    renew=False,
                )

                user = get_user(
                    db, context.principal_id
                )

                return {
                    **session_data(context),
                    "username": user["username"],
                    "display_name": user["display_name"],
                }

    @app.post("/api/v2/auth/logout", status_code=204)
    def logout(
        request: Request,
        transport=Depends(dev_transport),
    ):
        token = csrf_token(request, transport)

        with open_db(path) as db:
            auth.logout(db, token)

        response = Response(status_code=204)
        clear_cookie(response, transport)
        return response

    @app.post("/api/v2/auth/reauthenticate")
    def reauthenticate(
        body: ReauthenticationBody,
        request: Request,
        transport=Depends(dev_transport),
    ):
        token = csrf_token(request, transport)

        with open_db(path) as db:
            context = auth.reauthenticate(
                db, token,
                body.password.get_secret_value(),
                origin=client_origin(request),
            )

        return session_data(context)

    @app.post("/api/v2/me/password", status_code=204)
    def change_password(
        body: PasswordBody,
        request: Request,
        transport=Depends(dev_transport),
    ):
        token = csrf_token(request, transport)

        with open_db(path) as db:
            auth.change_password(
                db,
                token,
                body.current_password.get_secret_value(),
                body.new_password.get_secret_value(),
                origin=client_origin(request),
            )

        response = Response(status_code=204)
        clear_cookie(response, transport)
        return response

    return app
