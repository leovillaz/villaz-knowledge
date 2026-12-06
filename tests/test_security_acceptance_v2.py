import sqlite3
import unittest

from unittest.mock import patch

import test_knowledge_api_v2 as base

from test_workspace_search_v2 import (
    conversation,
)

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
    lifecycle,
)

from villaz_knowledge.content_database import (
    content_database,
)

from villaz_knowledge.api.knowledge_v2 import (
    open_scope_database,
)


COOKIE = "__Host-villaz_v2_session"


class SecurityAcceptanceTests(unittest.TestCase):

    expected_runtime_schema = 6005

    setUp = base.KnowledgeApiV2Tests.setUp
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call
    grant = base.KnowledgeApiV2Tests.grant
    page_version = base.KnowledgeApiV2Tests.page_version

    def test_content_connection_denies_sensitive_reads(self):
        with content_database(self.path) as db:
            for statement in (
                "SELECT password_hash FROM credentials",
                "SELECT token_hash FROM sessions",
                "SELECT * FROM credentials",
                "SELECT email FROM users",
                "SELECT * FROM login_limits",
                "SELECT * FROM audit_events",
            ):
                with self.subTest(statement=statement):
                    with self.assertRaises(sqlite3.DatabaseError):
                        db.execute(statement).fetchall()

    def test_content_connection_denies_privileged_writes(self):
        statements = (
            "UPDATE principals SET global_role='administrator'",
            "UPDATE credentials SET credential_version=99",
            "DELETE FROM sessions",
            "UPDATE sessions SET idle_expires=9999999999",
            "DELETE FROM workspace_memberships",
            "UPDATE workspaces SET acl_version=1",
            "UPDATE workspaces SET owner_id=NULL",
            "UPDATE document_generations SET generation=1",
            "DELETE FROM document_revisions",
            "DELETE FROM pages_search",
            "DELETE FROM message_search",
            "DELETE FROM pages_search_data",
            "DELETE FROM audit_events",
            "DROP TABLE principals",
            "CREATE TABLE unexpected(id TEXT)",
            "ATTACH DATABASE ':memory:' AS unexpected",
            "PRAGMA foreign_keys=OFF",
            "PRAGMA writable_schema=ON",
            "PRAGMA user_version=5",
        )

        with content_database(
            self.path, writable=True
        ) as db:
            with auth._transaction(db):
                for statement in statements:
                    with self.subTest(statement=statement):
                        with self.assertRaises(
                            sqlite3.DatabaseError
                        ):
                            db.execute(statement)

                self.assertEqual(
                    db.execute(
                        "PRAGMA foreign_keys"
                    ).fetchone()[0],
                    1,
                )

    def test_read_connection_cannot_mutate_content(self):
        with content_database(self.path) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(
                    "UPDATE documents SET title='Alterado'"
                )

    def test_session_lookup_capability_is_temporary(self):
        token = self.client.cookies.get(COOKIE)

        with content_database(self.path) as db:
            db.execute("BEGIN")

            try:
                context = auth.require_session(
                    db, token
                )

                self.assertEqual(
                    context.principal_id, self.owner
                )

                with self.assertRaises(
                    sqlite3.DatabaseError
                ):
                    db.execute(
                        "SELECT token_hash FROM sessions"
                    )

            finally:
                db.rollback()

    def test_knowledge_activity_renews_idle_session(self):
        token = self.client.cookies.get(COOKIE)

        with open_scope_database(self.path) as db:
            with auth._transaction(db):
                original = auth.require_session(
                    db, token
                )

        simulated = (
            original.idle_expires
            - auth.IDLE_SECONDS
            + 120
        )

        with patch.object(
            auth, "_now", return_value=simulated
        ):
            self.call(
                self.client, "GET",
                f"/pages/{self.page}",
            )

            with open_scope_database(self.path) as db:
                with auth._transaction(db):
                    renewed = auth.require_session(
                        db, token
                    )

        self.assertGreater(
            renewed.idle_expires,
            original.idle_expires,
        )

        self.assertEqual(
            renewed.absolute_expires,
            original.absolute_expires,
        )

    def test_denied_access_audit_omits_resource(self):
        self.call(
            self.peer, "GET",
            f"/pages/{self.page}", 404,
        )

        with open_scope_database(self.path) as db:
            event = db.execute("""
                SELECT actor_id, target_id,
                       workspace_id, result
                FROM audit_events
                WHERE action='ACCESS_DENIED'
                ORDER BY rowid DESC
                LIMIT 1
            """).fetchone()

        self.assertEqual(
            event,
            (
                self.other,
                None,
                None,
                "denied",
            ),
        )

    def test_revocation_prevents_subsequent_write(self):
        self.grant("editor")
        previous = self.page_version()

        with open_scope_database(self.path) as db:
            version = db.execute("""
                SELECT acl_version FROM workspaces
                WHERE id=?
            """, (
                self.workspace,
            )).fetchone()[0]

            acl.remove_member(
                db,
                self.owner_token,
                self.workspace,
                self.other,
                expected_acl_version=version,
            )

        self.call(
            self.peer, "PATCH",
            f"/pages/{self.page}", 404,
            json={
                **previous,
                "title": "Alteração indevida",
                "content": "Não confirmar",
            },
        )

        page = self.call(
            self.client, "GET",
            f"/pages/{self.page}",
        )

        self.assertEqual(
            page["content"], "Segredo sintético A"
        )

    def test_fts_writes_and_reads_remain_operational(self):
        page = self.call(
            self.client, "POST",
            f"/workspaces/{self.workspace}/pages",
            201,
            json={
                "title": "Teste FTS",
                "content": "marcadorindependente",
            },
        )

        result = self.call(
            self.client, "GET",
            f"/workspaces/{self.workspace}/search",
            params={
                "q": "marcadorindependente",
            },
        )

        self.assertEqual(result["total"], 1)
        self.assertEqual(
            result["items"][0]["id"],
            page["document_id"],
        )

        result = self.call(
            self.client, "POST",
            f"/workspaces/{self.workspace}/"
            "conversations/import",
            json=[
                conversation(
                    text="marcadormensagem"
                )
            ],
        )

        self.assertEqual(
            result["imported"], 1
        )

        result = self.call(
            self.client, "GET",
            f"/workspaces/{self.workspace}/"
            "conversations/search",
            params={"q": "marcadormensagem"},
        )

        self.assertEqual(result["total"], 1)

    def test_pending_fts_denies_direct_shadow_writes(self):
        from villaz_knowledge import knowledge

        token = self.client.cookies.get(COOKIE)

        current = self.call(
            self.client, "GET",
            f"/pages/{self.page}",
        )

        with content_database(
            self.path, writable=True
        ) as db:

            with auth._transaction(db):

                acl.require_access(
                    db,
                    token,
                    self.workspace,
                    acl.Action.EDIT_PAGE,
                )

                knowledge.update_document(
                    db,
                    self.page,
                    current["revision"],
                    title=current["title"],
                    content="ftsfixmarcador",
                    expected_generation=(
                        current["generation"]
                    ),
                )

                # A transação ainda não foi confirmada.
                self.assertTrue(db.in_transaction)
                self.assertTrue(db._fts_pending)

                # A capacidade interna já foi encerrada.
                self.assertFalse(db._fts_internal)

                for table in (
                    "pages_search_data",
                    "message_search_data",
                ):
                    with self.subTest(table=table):
                        with self.assertRaises(
                            sqlite3.DatabaseError
                        ):
                            db.execute(
                                f"DELETE FROM {table} WHERE 0"
                            )

                self.assertFalse(db._fts_internal)

        result = self.call(
            self.client, "GET",
            f"/workspaces/{self.workspace}/search",
            params={"q": "ftsfixmarcador"},
        )

        self.assertEqual(result["total"], 1)

        self.assertEqual(
            result["items"][0]["id"],
            self.page,
        )

        with open_scope_database(self.path) as db:
            self.assertEqual(
                db.execute(
                    "PRAGMA integrity_check"
                ).fetchall(),
                [("ok",)],
            )

            self.assertEqual(
                db.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall(),
                [],
            )

    def prepare_lifecycle(self):
        lifecycle.migrate_candidate(self.path)

    def test_route_inventory_and_default_denial(self):
        """Toda rota de conhecimento registrada entra na matriz."""

        self.prepare_lifecycle()
        version = self.page_version()

        workspace = self.workspace

        self.call(
            self.client, "POST",
            f"/workspaces/{workspace}/conversations/import",
            json=[conversation()],
        )

        catalog = self.call(
            self.client, "GET",
            f"/workspaces/{workspace}/conversations",
        )

        conversation_id = catalog["items"][0]["id"]

        tag = self.call(
            self.client, "POST",
            f"/workspaces/{workspace}/tags",
            201,
            json={"name": "Security Test"},
        )["id"]

        # Dados sintaticamente válidos.
        # A autorização deve falhar antes da operação.
        bodies = {
            ("POST", "/workspaces"): {
                "name": "Workspace sintético",
            },
            ("PATCH", "/workspaces/{workspace_id}"): {
                "name": "Alterado",
                "expected_name": "Principal",
                "expected_acl_version": 1,
            },
            ("DELETE", "/workspaces/{workspace_id}"): {
                "confirmation": "Principal",
                "expected_acl_version": 1,
            },
            ("POST", "/workspaces/{workspace_id}/pages"): {
                "title": "Página sintética",
            },
            ("PATCH", "/pages/{page_id}"): {
                **version,
                "title": "Alterado",
                "content": "Não autorizado",
            },
            ("POST", "/pages/{page_id}/trash"): version,
            (
                "POST",
                "/pages/{page_id}/revisions/{revision}/restore",
            ): {
                **version,
                "expected_target_created_at": "synthetic",
                "confirmed_delete_count": 0,
            },
            (
                "POST",
                "/workspaces/{workspace_id}/projects",
            ): {
                "name": "Projeto sintético",
            },
            ("PATCH", "/projects/{project_id}"): {
                "name": "Alterado",
                "expected_workspace_id": workspace,
                "expected_acl_version": 1,
                "expected_updated_at": "synthetic",
            },
            ("POST", "/workspaces/{workspace_id}/tags"): {
                "name": "Tag sintética",
            },
            ("PATCH", "/pages/{page_id}/project"): {
                **version,
                "project_id": None,
            },
            ("POST", "/pages/{page_id}/move"): {
                **version,
                "parent_id": None,
                "position": 0,
                "expected_parent_id": None,
                "expected_position": 0,
            },
            ("POST", "/pages/{page_id}/restore"): version,
            ("POST", "/pages/{page_id}/transfer"): {
                **version,
                "workspace_id": self.other_workspace,
                "expected_destination_acl_version": 1,
                "expected_parent_id": None,
                "expected_position": 0,
                "confirmed_count": 1,
                "fingerprint": "0" * 64,
            },
            (
                "POST",
                "/workspaces/{workspace_id}/conversations/import",
            ): [conversation("matrix-record")],
        }

        anonymous = self.new_client()

        routes = set()

        for route in self.app.routes:
            template = getattr(route, "path", "")

            if not template.startswith("/api/v2/"):
                continue

            if template.startswith((
                "/api/v2/auth/",
                "/api/v2/me/",
                "/api/v2/admin/",
            )):
                continue

            from villaz_knowledge.api.sharing_v2 import (
                SHARING_PATHS,
            )

            if template in SHARING_PATHS:
                continue

            relative = template.removeprefix(
                "/api/v2"
            )

            for method in route.methods:

                key = (method, relative)

                self.assertNotIn(
                    key, routes,
                    "Rota duplicada",
                )

                routes.add(key)

                # Metadados operacionais necessários antes
                # do login. Exceção estritamente limitada:
                # nenhuma informação de conhecimento,
                # credencial ou identidade é retornada.
                if relative == "/runtime":
                    self.assertEqual(method, "GET")

                    expected = {
                        "environment": "dev",
                        "schema_version": (
                            self.expected_runtime_schema
                        ),
                    }

                    for runtime_client in (
                        anonymous, self.peer
                    ):
                        result = runtime_client.get(
                            "/api/v2/runtime"
                        )

                        self.assertEqual(
                            result.status_code,
                            200,
                            result.text,
                        )

                        self.assertEqual(
                            result.json(),
                            expected,
                        )

                        self.assertEqual(
                            result.headers["cache-control"],
                            "no-store",
                        )

                        self.assertNotIn(
                            "www-authenticate",
                            result.headers,
                        )

                    # Continua proibido acessar conteúdo
                    # sem uma sessão válida.
                    self.assertEqual(
                        anonymous.get(
                            "/api/v2/workspaces"
                        ).status_code,
                        401,
                    )

                    continue

                values = {
                    "workspace_id": workspace,
                    "page_id": self.page,
                    "project_id": self.project,
                    "conversation_id": conversation_id,
                    "target_id": tag,
                    "revision": 1,
                }

                if relative == "/workspaces/{workspace_id}/lifecycle/{operation}":
                    for operation in (
                        "workspace-trash", "workspace-restore",
                        "page-trash", "page-restore", "page-purge", "trash-empty",
                    ):
                        path = relative.format(**values, operation=operation)
                        page_id = self.page if operation.startswith("page-") else None
                        kwargs = (
                            {"params": {"page_id": page_id} if page_id else {}}
                            if method == "GET" else
                            {"json": {"page_id": page_id, "fingerprint": "0" * 64,
                                      "expected_acl_version": 1, "confirmation": ""}}
                        )
                        with self.subTest(method=method, operation=operation):
                            result = anonymous.request(method, "/api/v2" + path, **kwargs)
                            self.assertIn(result.status_code, (401, 403), result.text)
                            result = self.peer.request(method, "/api/v2" + path, **kwargs)
                            self.assertEqual(result.status_code, 404, result.text)
                    continue

                path = relative.format(**values)

                params = {
                    "q": "segredo",
                }

                if relative.endswith(
                    "/transfer-preview"
                ):
                    params["workspace_id"] = (
                        self.other_workspace
                    )

                kwargs = {"params": params}

                if key in bodies:
                    kwargs["json"] = bodies[key]

                with self.subTest(
                    method=method, route=relative
                ):
                    result = anonymous.request(
                        method,
                        "/api/v2" + path,
                        **kwargs,
                    )

                    self.assertIn(
                        result.status_code,
                        (401, 403),
                        result.text,
                    )

                    # Nenhum workspace privado pode
                    # ser acessado pela segunda identidade.
                    #
                    # Listar workspaces próprios e criar
                    # workspace são operações legítimas.
                    if relative == "/trashed-workspaces":
                        result = self.peer.request(method, "/api/v2" + path, **kwargs)
                        self.assertEqual(result.status_code, 200, result.text)
                        self.assertEqual(result.json(), [])
                    elif relative != "/workspaces":
                        result = self.peer.request(
                            method,
                            "/api/v2" + path,
                            **kwargs,
                        )

                        self.assertEqual(
                            result.status_code,
                            404,
                            result.text,
                        )

        self.assertGreaterEqual(
            len(routes), 35
        )

        print(
            "\nRotas de conhecimento verificadas:",
            len(routes),
        )


if __name__ == "__main__":
    unittest.main()
