"""Limites de requisição e cabeçalhos de privacidade da API."""

import re
import sqlite3

from fastapi import HTTPException

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

LOGIN_PATH = "/api/v1/auth/login"
LOGIN_BODY_LIMIT = 16 * 1024
DEFAULT_BODY_LIMIT = 256 * 1024
# Cada caractere fora do BMP pode ocupar 12 bytes em JSON escapado.
PAGE_BODY_LIMIT = 24_000_000 + DEFAULT_BODY_LIMIT
PAGE_BODY_ROUTES = {
    "POST": re.compile(r"/api/v[12]/workspaces/[^/]+/pages/?"),
    "PATCH": re.compile(r"/api/v[12]/pages/[^/]+/?"),
}


def database_unavailable(error, detail):
    code = getattr(error, "sqlite_errorcode", 0) & 0xFF
    if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
        return HTTPException(503, "Banco ocupado. Tente novamente.", headers={"Retry-After": "1"})
    return HTTPException(503, detail)


class HttpProtection:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def protected_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
            await send(message)

        path = scope["path"]
        method = scope["method"]
        page_route = PAGE_BODY_ROUTES.get(method)
        if path.rstrip("/") in {
            LOGIN_PATH,
            "/api/v2/auth/login",
            "/api/v2/auth/reauthenticate",
            "/api/v2/me/password",
        }:
            limit = LOGIN_BODY_LIMIT
        elif page_route and page_route.fullmatch(path):
            limit = PAGE_BODY_LIMIT
        else:
            limit = DEFAULT_BODY_LIMIT

        request_headers = Headers(scope=scope)
        lengths = request_headers.getlist("content-length")
        declared = None
        if lengths:
            if (len(lengths) != 1 or request_headers.getlist("transfer-encoding")
                    or not re.fullmatch(r"[0-9]+", lengths[0])):
                await self.reject(scope, receive, protected_send, 400)
                return
            digits = lengths[0].lstrip("0") or "0"
            if len(digits) > len(str(limit)) or int(digits) > limit:
                await self.reject(scope, receive, protected_send, 413)
                return
            declared = int(digits)

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                await self.reject(scope, receive, protected_send, 413)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if declared is not None and declared != len(body):
            await self.reject(scope, receive, protected_send, 400)
            return

        async def buffered_receive():
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": bytes(body)}
            body = None
            return message

        await self.app(scope, buffered_receive, protected_send)

    @staticmethod
    async def reject(scope, receive, send, status):
        detail = "Corpo da requisição excede o limite." if status == 413 else "Requisição inválida."
        await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)
