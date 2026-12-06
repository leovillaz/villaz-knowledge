import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
    workspace_scope as scope,
)

from villaz_knowledge.identity import create_user

from villaz_knowledge.identity_candidate import (
    build_candidate,
    candidate_database,
    CandidateError,
)

from villaz_knowledge.api.knowledge_v2 import (
    create_knowledge_test_app,
    open_scope_database,
)


PASSWORD = "synthetic-knowledge-api-password"
ORIGIN = "https://knowledge.example.test"


class KnowledgeApiV2Tests(unittest.TestCase):

    expected_runtime_schema = 6004

    def setUp(self):
        root = Path(self.enterContext(
            tempfile.TemporaryDirectory()
        ))

        self.path = root / "scope.sqlite3"

        self.admin = build_candidate(
            self.path,
            username="admin",
            display_name="Admin",
            password=PASSWORD,
        )

        with candidate_database(self.path) as db:
            with auth._transaction(db):
                self.owner = self.create_user(
                    db, "owner"
                )

                self.other = self.create_user(
                    db, "other"
                )

                self.workspace = db.execute(
                    "SELECT id FROM workspaces"
                ).fetchone()[0]

                acl.install_workspace_acl(
                    db, legacy_owner_id=self.owner
                )

            scope.install_workspace_scope(
                db,
                legacy_owner_id=self.owner,
                fallback_workspace_id=self.workspace,
            )

            self.owner_token = auth.login(
                db, "owner", PASSWORD,
                origin="127.0.0.1",
            ).token

            other_token = auth.login(
                db, "other", PASSWORD,
                origin="127.0.0.1",
            ).token

            self.other_workspace = (
                scope.create_workspace(
                    db, other_token, "Privado"
                )
            )

            self.project = scope.create_project(
                db, self.owner_token,
                self.workspace, "Projeto A",
            )["id"]

            self.page = scope.create_page(
                db, self.owner_token,
                self.workspace,
                "Página A", "Segredo sintético A",
                project_id=self.project,
            )["document_id"]

            self.other_page = scope.create_page(
                db, other_token,
                self.other_workspace,
                "Página B", "Segredo sintético B",
            )["document_id"]

        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_ENV": "dev",
            "VILLAZ_AUTH_ORIGIN": ORIGIN,
            "VILLAZ_AUTH_ALLOW_HTTP": "0",
        }))

        self.app = create_knowledge_test_app(
            self.path
        )

        self.client = self.new_client("owner")
        self.peer = self.new_client("other")

    def test_runtime_metadata(self):
        client = self.new_client()
        response = client.get("/api/v2/runtime")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "environment": "dev",
            "schema_version": self.expected_runtime_schema,
        })
        self.assertEqual(
            response.headers["cache-control"], "no-store"
        )
        self.assertEqual(
            client.get("/api/v2/workspaces").status_code, 401
        )

    def create_user(self, db, username):
        return create_user(
            db,
            username=username,
            display_name=username,
            password=PASSWORD,
            must_change_password=False,
        )

    def new_client(self, username=None):
        client = self.enterContext(TestClient(
            self.app,
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
            client=("127.0.0.1", 12345),
            follow_redirects=False,
        ))

        if username is not None:
            response = client.post(
                "/api/v2/auth/login",
                json={
                    "username": username,
                    "password": PASSWORD,
                },
            )

            self.assertEqual(
                response.status_code, 200,
                response.text,
            )

            client.headers["X-VillaZ-CSRF"] = (
                response.json()["csrf_token"]
            )

        return client

    def call(
        self, client, method, path, status=200,
        **kwargs,
    ):
        response = client.request(
            method, "/api/v2" + path, **kwargs
        )

        self.assertEqual(
            response.status_code, status,
            response.text,
        )

        return response.json()

    def grant(self, role):
        with open_scope_database(self.path) as db:
            version = db.execute("""
                SELECT acl_version
                FROM workspaces WHERE id=?
            """, (
                self.workspace,
            )).fetchone()[0]

            acl.set_member(
                db, self.owner_token,
                self.workspace, self.other, role,
                expected_acl_version=version,
            )

    def page_version(self, page=None):
        current = self.call(
            self.client, "GET",
            f"/pages/{page or self.page}",
        )

        return {
            "expected_workspace_id": (
                current["workspace_id"]
            ),
            "expected_acl_version": (
                current["acl_version"]
            ),
            "expected_revision": current["revision"],
            "expected_generation": (
                current["generation"]
            ),
        }

    def edit(self, client=None, version=None):
        return self.call(
            client or self.client,
            "PATCH",
            f"/pages/{self.page}",
            json={
                **(version or self.page_version()),
                "title": "Página A",
                "content": "Segunda revisão",
            },
        )

    def test_workspace_lists_are_isolated(self):
        for client, expected in (
            (self.client, self.workspace),
            (self.peer, self.other_workspace),
        ):
            rows = self.call(
                client, "GET", "/workspaces"
            )

            self.assertEqual(
                {row["id"] for row in rows},
                {expected},
            )

    def test_admin_has_no_implicit_access(self):
        admin = self.new_client("admin")

        self.assertEqual(
            self.call(
                admin, "GET", "/workspaces"
            ),
            [],
        )

        self.call(
            admin, "GET",
            f"/pages/{self.page}", 404,
        )

    def test_private_resources_match_missing_response(self):
        paths = (
            (
                f"/pages/{self.page}",
                "/pages/missing",
            ),
            (
                f"/pages/{self.page}/revisions",
                "/pages/missing/revisions",
            ),
            (
                f"/projects/{self.project}",
                "/projects/missing",
            ),
            (
                f"/workspaces/{self.workspace}/pages",
                "/workspaces/missing/pages",
            ),
            (
                f"/workspaces/{self.workspace}/projects",
                "/workspaces/missing/projects",
            ),
        )

        for real, missing in paths:
            with self.subTest(path=real):
                self.assertEqual(
                    self.call(
                        self.peer, "GET", real, 404
                    ),
                    self.call(
                        self.peer, "GET", missing, 404
                    ),
                )

    def test_authentication_and_csrf_required(self):
        anonymous = self.new_client()

        self.call(
            anonymous, "GET",
            f"/pages/{self.page}", 401,
        )

        body = {
            **self.page_version(),
            "title": "Alteração",
            "content": "Não autorizada",
        }

        self.client.headers.pop("X-VillaZ-CSRF")

        self.call(
            self.client, "PATCH",
            f"/pages/{self.page}", 403,
            json=body,
        )

    def test_viewer_reads_but_cannot_edit(self):
        self.grant("viewer")

        self.call(
            self.peer, "GET",
            f"/pages/{self.page}",
        )

        self.call(
            self.peer, "PATCH",
            f"/pages/{self.page}", 403,
            json={
                **self.page_version(),
                "title": "Não autorizado",
                "content": "",
            },
        )

        self.call(
            self.peer, "POST",
            f"/workspaces/{self.workspace}/pages",
            403,
            json={"title": "Não autorizado"},
        )

    def test_editor_can_edit_not_restore_history(self):
        self.grant("editor")
        self.edit(self.peer)

        history = self.call(
            self.peer, "GET",
            f"/pages/{self.page}/revisions",
        )

        self.call(
            self.peer, "POST",
            f"/pages/{self.page}/revisions/1/restore",
            403,
            json={
                **self.page_version(),
                "expected_target_created_at": (
                    history["items"][0]["created_at"]
                ),
                "confirmed_delete_count": 1,
            },
        )

    def test_cross_workspace_project_is_rejected(self):
        self.call(
            self.peer, "POST",
            f"/workspaces/{self.other_workspace}/pages",
            404,
            json={
                "title": "Página inválida",
                "project_id": self.project,
            },
        )

    def test_viewer_cannot_discover_trash(self):
        self.grant("viewer")

        self.call(
            self.client, "POST",
            f"/pages/{self.page}/trash",
            json=self.page_version(),
        )

        self.call(
            self.peer, "GET",
            f"/pages/{self.page}", 404,
        )

        self.call(
            self.peer, "GET",
            f"/pages/{self.page}/revisions", 404,
        )

        self.call(
            self.peer, "GET",
            f"/workspaces/{self.workspace}/pages",
            403,
            params={"trashed": "true"},
        )

        details = self.call(
            self.peer, "GET",
            f"/projects/{self.project}",
        )

        self.assertEqual(details["pages"], [])

    def test_stale_acl_blocks_write(self):
        version = self.page_version()

        self.grant("editor")

        self.call(
            self.client, "PATCH",
            f"/pages/{self.page}", 409,
            json={
                **version,
                "title": "Página A",
                "content": "ACL desatualizada",
            },
        )

    def test_revision_restore_confirmation_and_aba(self):
        self.edit()

        history = self.call(
            self.client, "GET",
            f"/pages/{self.page}/revisions",
        )

        old_version = self.page_version()

        self.assertEqual(
            history["generation"],
            old_version["expected_generation"],
        )

        body = {
            **old_version,
            "expected_target_created_at": (
                history["items"][0]["created_at"]
            ),
            "confirmed_delete_count": 0,
        }

        path = (
            f"/pages/{self.page}/revisions/1/restore"
        )

        self.call(
            self.client, "POST", path, 409,
            json=body,
        )

        body["confirmed_delete_count"] = 1

        restored = self.call(
            self.client, "POST", path, json=body
        )

        self.assertEqual(restored["revision"], 1)

        self.assertGreater(
            restored["generation"],
            history["generation"],
        )

        self.edit()

        # Revisão numérica voltou a 2, mas a
        # geração antiga não pode ser reutilizada.
        self.call(
            self.client, "POST", path, 409,
            json=body,
        )

    def test_audit_failure_rolls_back_content(self):
        version = self.page_version()

        with patch.object(
            acl, "_audit",
            side_effect=RuntimeError("synthetic"),
        ):
            self.call(
                self.client, "PATCH",
                f"/pages/{self.page}", 503,
                json={
                    **version,
                    "title": "Alteração",
                    "content": "Não confirmar",
                },
            )

        current = self.call(
            self.client, "GET",
            f"/pages/{self.page}",
        )

        self.assertEqual(
            current["content"], "Segredo sintético A"
        )

        self.assertEqual(
            current["generation"],
            version["expected_generation"],
        )

    def test_experimental_boundary(self):
        with self.assertRaises(CandidateError):
            with candidate_database(self.path):
                pass

        for path in (
            "/api/v1/workspaces",
            "/api/v1/projects",
            "/api/v1/conversations",
        ):
            self.assertEqual(
                self.client.get(path).status_code,
                404,
            )

        with patch.dict(os.environ, {
            "VILLAZ_ENV": "prd",
        }):
            self.call(
                self.client, "GET",
                "/workspaces", 403,
            )


if __name__ == "__main__":
    unittest.main()
