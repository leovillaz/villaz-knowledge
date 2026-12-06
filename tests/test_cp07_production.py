import os
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from villaz_knowledge import lifecycle, schema_v6
from villaz_knowledge.api.production import create_production_api, ProductionGateway
from villaz_knowledge.api.knowledge_v2 import open_scope_database
from villaz_knowledge.identity_candidate import candidate_database
import test_knowledge_api_v2 as fixture


class ProductionTests(unittest.TestCase):
    create_user = fixture.KnowledgeApiV2Tests.create_user
    new_client = fixture.KnowledgeApiV2Tests.new_client

    def setUp(self):
        fixture.KnowledgeApiV2Tests.setUp(self)
        lifecycle.migrate_candidate(self.path)
        with open_scope_database(self.path) as db:
            schema_v6.promote_candidate(db)
        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_ENV": "prd", "VILLAZ_API_V2_PRD": "1",
            "VILLAZ_DATABASE": str(self.path), "VILLAZ_PRD_DATABASE": str(self.path),
            "VILLAZ_AUTH_DATABASE": "", "VILLAZ_DEV_ROOT": str(self.path.parent / "dev"),
        }))

    def test_runtime_metadata(self):
        app = create_production_api()

        with TestClient(
            app, base_url=fixture.ORIGIN,
            client=("127.0.0.1", 12345),
        ) as client:
            response = client.get("/api/v2/runtime")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {
                "environment": "prd",
                "schema_version": 6,
            })
            self.assertEqual(
                response.headers["cache-control"], "no-store"
            )
            self.assertNotIn(
                "www-authenticate", response.headers
            )
            self.assertEqual(
                client.get("/api/v2/workspaces").status_code,
                401,
            )
            self.assertEqual(
                client.get("/api/v2/auth/session").status_code,
                401,
            )

        for origin in (
            fixture.ORIGIN.replace("https:", "http:"),
            "https://wrong.example.test",
        ):
            with TestClient(
                app, base_url=origin,
                client=("127.0.0.1", 12345),
            ) as client:
                self.assertEqual(
                    client.get("/api/v2/runtime").status_code,
                    403,
                )

    def test_config_deny_by_default(self):
        for settings in (
            {"VILLAZ_API_V2_PRD":"0"}, {"VILLAZ_ENV":"dev"},
            {"VILLAZ_AUTH_ALLOW_HTTP":"1"}, {"VILLAZ_PRD_DATABASE":"/invalid"},
            {"VILLAZ_AUTH_DATABASE":"/legacy"}, {"VILLAZ_DEV_ROOT":str(self.path.parent)},
        ):
            with self.subTest(settings=settings), patch.dict(os.environ, settings):
                with self.assertRaises(RuntimeError):
                    create_production_api()

    def test_candidate_version_rejected(self):
        # This uses the actual final fixture but requests an incompatible capability.
        with self.assertRaises(RuntimeError):
            with candidate_database(self.path, version=6005):
                pass

    def test_rejects_experimental_identity(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=6005")
            db.execute("PRAGMA application_id=0x565A4332")
        with self.assertRaises(RuntimeError):
            create_production_api()

    def test_https_cookie_rbac_and_v1_absent(self):
        app = create_production_api()
        with TestClient(app, base_url=fixture.ORIGIN, headers={"Origin":fixture.ORIGIN}, client=("127.0.0.1", 12345)) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            self.assertEqual(client.get("/api/v1/workspaces").status_code, 404)
            self.assertEqual(client.get("/api/v2/workspaces").status_code, 401)
            login = client.post("/api/v2/auth/login", json={"username":"owner", "password":fixture.PASSWORD})
            self.assertEqual(login.status_code, 200, login.text)
            cookie = login.headers["set-cookie"].lower()
            for part in ("__host-villaz_v2_session", "secure", "httponly", "samesite=strict", "path=/"):
                self.assertIn(part, cookie)
            self.assertNotIn("domain=", cookie)
            client.headers["X-VillaZ-CSRF"] = login.json()["csrf_token"]
            self.assertEqual(client.get(f"/api/v2/pages/{self.page}").status_code, 200)
            self.assertEqual(client.get(f"/api/v2/pages/{self.other_page}").status_code, 404)
            self.assertEqual(client.get("/api/v2/admin/users").status_code, 403)
            self.assertEqual(client.post("/api/v2/auth/logout", headers={"X-VillaZ-CSRF":"invalid"}).status_code, 403)
        with TestClient(app, base_url=fixture.ORIGIN.replace("https:", "http:")) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 403)
        with TestClient(app, base_url="https://wrong.example.test") as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 403)

    def test_audit_prd_denial(self):
        app = create_production_api()
        with TestClient(app, base_url=fixture.ORIGIN) as client:
            r = client.get("/api/v2/workspaces")
            self.assertEqual(r.status_code, 401)
        with candidate_database(self.path, version=6) as db:
            result = db.execute("SELECT result, target_id FROM audit_events WHERE correlation_id=?",
                                (r.headers["X-VillaZ-Request-ID"],)).fetchall()
            self.assertEqual(result, [("denied", None)])

    def test_gateway_static_and_unknown_api(self):
        app = create_production_api()
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "index.html").write_text("<html>synthetic</html>")
            gateway = ProductionGateway(app, folder)
            with TestClient(gateway, base_url=fixture.ORIGIN) as client:
                root = client.get("/")
                self.assertEqual(root.status_code, 200)
                self.assertIn("script-src 'self'", root.headers["content-security-policy"])
                self.assertEqual(root.headers["cache-control"], "no-store")
                self.assertEqual(client.get("/api/v1/anything").status_code, 404)
                self.assertEqual(client.get("/pyproject.toml").status_code, 404)
            with TestClient(gateway, base_url=fixture.ORIGIN.replace("https:", "http:")) as client:
                self.assertEqual(client.get("/").status_code, 403)
