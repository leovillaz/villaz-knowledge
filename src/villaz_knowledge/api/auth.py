"""Sessões do administrador e proteção das operações REST."""

import hashlib
import ipaddress
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from villaz_knowledge.api.http import database_unavailable
from villaz_knowledge.auth import (
    MAX_PASSWORD, PASSWORD_HASHER, administrator_hash, authentication_database,
)
from villaz_knowledge.database import SCHEMA_VERSION

ABSOLUTE_SECONDS = 30 * 24 * 60 * 60
LOGIN_ATTEMPTS = 5
LOGIN_WINDOW = 5 * 60
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
router = APIRouter(prefix="/api/v1/auth")


@dataclass(frozen=True)
class Transport:
    origin: str
    secure: bool
    environment: str

    @property
    def cookie(self):
        return "__Host-villaz_session" if self.secure else "villaz_dev_session"


@dataclass(frozen=True)
class Session:
    token_hash: bytes
    csrf_token: str
    transport: Transport


class LoginBody(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD)


def unavailable():
    return HTTPException(503, "Autenticação indisponível.")


def idle_seconds():
    value = os.environ.get("VILLAZ_AUTH_IDLE_SECONDS", "0")
    if not re.fullmatch(r"[0-9]{1,7}", value) or int(value) > ABSOLUTE_SECONDS:
        raise unavailable()
    return int(value)


def is_loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def require_transport(request: Request):
    environment = os.environ.get("VILLAZ_ENV", "")
    origin = os.environ.get("VILLAZ_AUTH_ORIGIN", "")
    allow_http = os.environ.get("VILLAZ_AUTH_ALLOW_HTTP", "0")
    try:
        url = urlsplit(origin)
        secure = url.scheme == "https"
        default_port = 443 if secure else 80
        host = url.hostname or ""
        authority = f"[{host}]" if ":" in host else host
        port = url.port
        if port is not None:
            authority += f":{port}"
        if (environment not in {"dev", "stg", "prd"}
                or allow_http not in {"0", "1"}
                or not re.fullmatch(r"[a-z0-9.:-]+", host)
                or port in {0, default_port}
                or origin != f"{url.scheme}://{authority}"):
            raise ValueError
        if secure:
            if allow_http != "0":
                raise ValueError
        elif (url.scheme != "http" or environment != "dev" or allow_http != "1"
              or not (host == "localhost" or is_loopback(host))):
            raise ValueError
    except ValueError:
        raise unavailable() from None

    if (request.scope["scheme"] != url.scheme
            or request.headers.getlist("host") != [url.netloc]
            or (not secure and (
                not request.client or not is_loopback(request.client.host)
                or any(header in request.headers for header in (
                    "forwarded", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host",
                ))
            ))):
        raise HTTPException(403, "Transporte não autorizado.")
    transport = Transport(origin, secure, environment)
    if "origin" in request.headers:
        require_origin(request, transport)
    return transport


def require_origin(request, transport):
    if request.headers.getlist("origin") != [transport.origin]:
        raise HTTPException(403, "Origem não autorizada.")


@contextmanager
def database():
    try:
        with authentication_database() as db:
            yield db
    except (KeyError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        raise database_unavailable(exc, "Autenticação indisponível.") from None


def session_token(request, transport):
    value = request.cookies.get(transport.cookie, "")
    return value if TOKEN_PATTERN.fullmatch(value) else None


def token_digest(token, purpose):
    return hashlib.sha256(purpose + token.encode("ascii"))


def require_session(request: Request, transport: Transport = Depends(require_transport)):
    idle = idle_seconds()
    with database() as db:
        administrator_hash(db)
        token = session_token(request, transport)
        if token is None:
            raise HTTPException(401, "Sessão ausente ou expirada.")

        session = Session(token_digest(token, b"session:").digest(),
                          token_digest(token, b"csrf:").hexdigest(), transport)
        now = int(time.time())
        active_session = """
            WHERE token_hash=? AND absolute_expires>? AND idle_expires>?
        """
        parameters = (session.token_hash, now, now)
        if not db.execute("SELECT 1 FROM sessions" + active_session, parameters).fetchone():
            raise HTTPException(401, "Sessão ausente ou expirada.")

        if request.method not in SAFE_METHODS:
            require_origin(request, transport)
            csrf = request.headers.getlist("X-VillaZ-CSRF")
            if (len(csrf) != 1 or not csrf[0].isascii()
                    or not secrets.compare_digest(session.csrf_token, csrf[0])):
                raise HTTPException(
                    403, "Token CSRF inválido. Reautentique para continuar.",
                    headers={"X-VillaZ-Auth-Error": "csrf"},
                )

        if idle:
            # A condição impede renovar uma sessão revogada durante a validação.
            changed = db.execute(
                "UPDATE sessions SET idle_expires=min(absolute_expires, max(idle_expires, ?)) "
                + active_session,
                (now + idle, *parameters),
            )
            if changed.rowcount != 1:
                raise HTTPException(401, "Sessão ausente ou expirada.")
    return session


def session_data(csrf, transport):
    return {
        "csrf_token": csrf,
        "environment": transport.environment,
        "schema_version": SCHEMA_VERSION,
    }


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response,
          transport: Transport = Depends(require_transport)):
    require_origin(request, transport)
    idle = idle_seconds()
    now = int(time.time())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        password_hash = administrator_hash(db)
        start, attempts = db.execute(
            "SELECT window_start, attempts FROM administrator WHERE id=1"
        ).fetchone()
        if now >= start + LOGIN_WINDOW:
            start, attempts = now, 0
        if attempts >= LOGIN_ATTEMPTS:
            raise HTTPException(429, "Muitas tentativas. Tente novamente mais tarde.",
                                headers={"Retry-After": str(start + LOGIN_WINDOW - now)})
        db.execute("UPDATE administrator SET window_start=?, attempts=? WHERE id=1",
                   (start, attempts + 1))

    try:
        PASSWORD_HASHER.verify(password_hash, body.password.get_secret_value())
    except VerifyMismatchError:
        raise HTTPException(401, "Senha inválida.") from None
    except UnicodeError:
        raise HTTPException(422, "Dados de login inválidos.") from None
    except (VerificationError, InvalidHashError):
        raise unavailable() from None

    token = secrets.token_urlsafe(32)
    previous = session_token(request, transport)
    now = int(time.time())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if administrator_hash(db) != password_hash:
            raise unavailable()
        if previous:
            db.execute("DELETE FROM sessions WHERE token_hash=?",
                       (token_digest(previous, b"session:").digest(),))
        db.execute("DELETE FROM sessions WHERE absolute_expires<=? OR idle_expires<=?", (now, now))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                   (token_digest(token, b"session:").digest(), now + ABSOLUTE_SECONDS,
                    now + (idle or ABSOLUTE_SECONDS)))
        db.execute("UPDATE administrator SET attempts=0 WHERE id=1")

    response.set_cookie(transport.cookie, token, max_age=ABSOLUTE_SECONDS,
                        httponly=True, secure=transport.secure, samesite="strict")
    return session_data(token_digest(token, b"csrf:").hexdigest(), transport)


@router.get("/session")
def session_info(session: Session = Depends(require_session)):
    return session_data(session.csrf_token, session.transport)


@router.post("/logout", status_code=204)
def logout(session: Session = Depends(require_session)):
    with database() as db:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (session.token_hash,))
    response = Response(status_code=204)
    response.delete_cookie(session.transport.cookie, httponly=True,
                           secure=session.transport.secure, samesite="strict")
    return response
