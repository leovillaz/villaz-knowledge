"""Request correlation and redacted denial audit in the isolated API v2."""
import logging
import sqlite3
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge.audit_context import request_correlation
from villaz_knowledge.api.auth import require_transport
from villaz_knowledge.production_config import configured_database


class AuditRequests:
    def __init__(self, app, *, path, open_db, allow_prd=False):
        self.app = app
        self.path = path
        self.open_db = open_db
        self.allow_prd = allow_prd

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v2/"):
            await self.app(scope, receive, send)
            return
        identifier = str(uuid4())
        reset = request_correlation.set(identifier)
        status = None

        async def correlated_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-VillaZ-Request-ID"] = identifier
            await send(message)

        try:
            await self.app(scope, receive, correlated_send)
            if status in (401, 403, 404, 429) and isinstance(scope.get("route"), APIRoute):
                await run_in_threadpool(self._record, scope, identifier)
        finally:
            request_correlation.reset(reset)

    def _record(self, scope, identifier):
        # Do not access the database for invalid or mismatched transport.
        try:
            transport = require_transport(Request(scope))
            if transport.environment != ("prd" if self.allow_prd else "dev"):
                return
            if self.allow_prd:
                configured_database(self.path)
        except (HTTPException, RuntimeError, OSError):
            return
        try:
            with self.open_db(self.path) as db, auth._transaction(db):
                if db.execute("SELECT 1 FROM audit_events WHERE correlation_id=? AND result='denied' LIMIT 1", (identifier,)).fetchone():
                    return
                # No supplied path, resource ID, username, IP, cookie or body.
                # An unbound denial is deliberately not attributed to an actor.
                auth._audit(db, "REQUEST_DENIED", "denied")
        except (sqlite3.Error, RuntimeError, OSError):
            logging.getLogger(__name__).warning("Não foi possível registrar negativa de requisição.")
