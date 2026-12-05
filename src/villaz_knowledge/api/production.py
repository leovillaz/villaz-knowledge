"""PRD v6 entry point. Launch only behind the explicitly trusted local proxy."""
import os
from pathlib import Path
from fastapi import Depends, HTTPException, Request
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from villaz_knowledge.api.auth import require_transport
from villaz_knowledge.api.auth_v2 import dev_transport
from villaz_knowledge.api.knowledge_v2 import create_knowledge_test_app
from villaz_knowledge.identity_candidate import candidate_database
from villaz_knowledge.production_config import configured_database
from villaz_knowledge.schema_integrity import validate_integrity
from villaz_knowledge.schema_versions import FINAL_VERSION
from villaz_knowledge.search_integrity import validate_search_projection


def create_production_api():
    path = configured_database()
    origin = os.environ["VILLAZ_AUTH_ORIGIN"]
    with candidate_database(path, version=FINAL_VERSION) as db:
        db.execute("BEGIN")
        validate_integrity(db, final_only=True)
        validate_search_projection(db)
        db.rollback()
    app = create_knowledge_test_app(path, production=True)

    def production_transport(request: Request, transport=Depends(require_transport)):
        try:
            configured_database(path)
            if transport.environment != "prd" or not transport.secure or transport.origin != origin:
                raise HTTPException(403, "Transporte não autorizado.")
            if request.scope["path"] == "/api/v1/health":
                with candidate_database(path, version=FINAL_VERSION) as db:
                    db.execute("SELECT 1 FROM workspaces LIMIT 1").fetchone()
        except (RuntimeError, OSError):
            raise HTTPException(503, "Configuração de produção indisponível.") from None
        return transport

    # All v2 route registrations use this exact dependency. DEV factories keep
    # their original guard. No v1 content router is imported here.
    app.dependency_overrides[dev_transport] = production_transport
    app.state.production_origin = origin
    app.state.production_path = path
    return app


class ProductionGateway:
    def __init__(self, api, dist):
        self.api = api
        self.static = StaticFiles(directory=dist, html=True, follow_symlink=False)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.api(scope, receive, send)
            return
        path = scope["path"]
        if path == "/api" or path.startswith("/api/"):
            await self.api(scope, receive, send)
            return

        async def secure_send(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["Cache-Control"] = "no-store"
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "no-referrer"
                h["Content-Security-Policy"] = (
                    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "font-src 'self'; img-src 'self' data:; connect-src 'self'; "
                    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            await send(message)
        try:
            transport = require_transport(Request(scope))
            configured_database(self.api.state.production_path)
            if (transport.environment != "prd" or not transport.secure
                    or transport.origin != self.api.state.production_origin):
                raise HTTPException(403, "Transporte não autorizado.")
            if path != "/" and not path.startswith(("/assets/", "/branding/")):
                raise HTTPException(404, "Não encontrado.")
            await self.static(scope, receive, secure_send)
        except StarletteHTTPException as exc:
            await JSONResponse({"detail": "Requisição não autorizada."},
                               status_code=exc.status_code)(scope, receive, secure_send)
        except (RuntimeError, OSError):
            await JSONResponse({"detail": "Configuração indisponível."},
                               status_code=503)(scope, receive, secure_send)


def create_app():
    raw = os.environ.get("VILLAZ_WEB_DIST", "")
    dist = Path(raw)
    if (not dist.is_absolute() or dist.resolve(strict=True) != dist
            or not (dist / "index.html").is_file()
            or not (dist / "assets").is_dir()
            or not (dist / "branding").is_dir()
            or not (dist.parent / ".release-profile").is_file()
            or (dist.parent / ".release-profile").read_text().strip() != "web-v6"):
        raise RuntimeError("PRD v6 frontend release not prepared.")
    return ProductionGateway(create_production_api(), str(dist))
