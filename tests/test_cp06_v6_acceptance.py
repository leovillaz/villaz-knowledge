"""Replay of the existing HTTP contracts on schema v6."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import test_administration_v2 as administration
import test_knowledge_api_v2 as knowledge
import test_knowledge_links_v2 as links
import test_security_acceptance_v2 as security
import test_session_binding_v2 as binding
import test_workspace_search_v2 as search
import test_workspace_sharing_v2 as sharing
from villaz_knowledge import lifecycle, schema_v6, schema_integrity
from villaz_knowledge.api.knowledge_v2 import open_scope_database


class FinalSchemaMixin:

    expected_runtime_schema = 6
    def setUp(self):
        super().setUp()
        lifecycle.migrate_candidate(self.path)
        with open_scope_database(self.path) as db:
            schema_v6.promote_candidate(db)
            schema_integrity.validate_integrity(db, final_only=True)

    def lifecycle_action(self, action, page):
        endpoint = f"/workspaces/{self.workspace}/lifecycle/{action}"
        preview = self.call(self.client, "GET", endpoint, params={"page_id": page})
        return self.call(self.client, "POST", endpoint, json={
            "page_id": preview["page_id"], "fingerprint": preview["fingerprint"],
            "expected_acl_version": preview["acl_version"], "confirmation": "",
        })


class FinalKnowledgeTests(FinalSchemaMixin, knowledge.KnowledgeApiV2Tests):
    def test_viewer_cannot_discover_trash(self):
        self.grant("viewer")
        self.lifecycle_action("page-trash", self.page)
        self.call(self.peer, "GET", f"/pages/{self.page}", 404)
        self.call(self.peer, "GET", f"/pages/{self.page}/revisions", 404)
        self.call(self.peer, "GET", f"/workspaces/{self.workspace}/pages", 403,
                  params={"trashed": "true"})
        self.assertEqual(self.call(self.peer, "GET", f"/projects/{self.project}")["pages"], [])

    def test_concurrent_http_edits_have_one_winner(self):
        self.grant("editor")
        version = self.page_version()
        gate = Barrier(2)
        def edit(client, value):
            gate.wait(timeout=10)
            response = client.patch(f"/api/v2/pages/{self.page}", json={
                **version, "title": "Concorrência sintética", "content": value,
            })
            return response.status_code, value
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(edit, self.client, "writer A")
            b = pool.submit(edit, self.peer, "writer B")
            results = [a.result(timeout=20), b.result(timeout=20)]
        self.assertEqual(sorted(status for status, _ in results), [200, 409])
        winner = next(value for status, value in results if status == 200)
        actual = self.call(self.client, "GET", f"/pages/{self.page}")
        self.assertEqual(actual["content"], winner)
        self.assertEqual(actual["revision"], version["expected_revision"] + 1)
        with open_scope_database(self.path) as db:
            schema_integrity.validate_integrity(db, final_only=True)

    def test_request_correlation_and_redacted_denials(self):
        def rows(identifier):
            with open_scope_database(self.path) as db:
                return db.execute("""SELECT action, result, actor_id, target_id, workspace_id
                    FROM audit_events WHERE correlation_id=?""", (identifier,)).fetchall()
        sent = "client-controlled-correlation"
        response = self.client.post(f"/api/v2/workspaces/{self.workspace}/pages", json={"title": "synthetic"},
                                    headers={"X-VillaZ-Request-ID": sent})
        self.assertEqual(response.status_code, 201)
        identifier = response.headers["X-VillaZ-Request-ID"]
        UUID(identifier)
        self.assertNotEqual(identifier, sent)
        self.assertTrue(any(r[0] == "PAGE_CREATED" for r in rows(identifier)))
        anonymous = self.new_client()
        for client, path, expected in (
            (anonymous, f"/pages/{self.page}", 401),
            (self.peer, f"/pages/{self.page}", 404),
            (self.peer, "/admin/users", 403),
            (self.peer, f"/workspaces/{self.workspace}/members", 404),
        ):
            with self.subTest(path=path):
                response = client.get("/api/v2" + path)
                self.assertEqual(response.status_code, expected)
                next_id = response.headers["X-VillaZ-Request-ID"]
                self.assertNotEqual(next_id, identifier)
                events = rows(next_id)
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0][1], "denied")
                self.assertEqual(events[0][3:], (None, None))
                identifier = next_id
        response = anonymous.get("/api/v2/not-a-route")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(rows(response.headers["X-VillaZ-Request-ID"]), [])


class FinalSearchTests(FinalSchemaMixin, search.WorkspaceSearchTests):
    def test_search_excludes_trashed_pages(self):
        self.lifecycle_action("page-trash", self.page)
        self.assertEqual(self.call(self.client, "GET", self.endpoint("search"),
                                  params={"q": "segredo"}), {"total": 0, "items": []})


class FinalLinksTests(FinalSchemaMixin, links.ManagementApiTests):
    def test_recover_with_new_parent(self):
        self.call(self.client, "POST", f"/pages/{self.page}/trash", 409,
                  json=self.page_version())
        child = self.new_page(self.page)
        self.lifecycle_action("page-trash", self.page)
        self.lifecycle_action("page-restore", self.page)
        actual = self.call(self.client, "GET", f"/pages/{child}")
        self.assertEqual(actual["parent_id"], self.page)
        self.assertEqual(actual["status"], "active")


class FinalAdministrationTests(FinalSchemaMixin, administration.AdministrationTests):
    pass


class FinalSharingTests(FinalSchemaMixin, sharing.WorkspaceSharingTests):
    pass


class FinalBindingTests(FinalSchemaMixin, binding.SessionBindingTests):
    pass


class FinalSecurityTests(FinalSchemaMixin, security.SecurityAcceptanceTests):
    def prepare_lifecycle(self):
        pass  # Already promoted in setup.

    def test_management_sql_capabilities(self):
        import sqlite3
        from villaz_knowledge import auth_sessions as auth
        from villaz_knowledge.management_database import admin_database, sharing_database
        token = self.client.cookies.get(security.COOKIE)
        forbidden = (
            "SELECT content FROM documents", "SELECT raw_json FROM conversations",
            "SELECT text_content FROM message_nodes", "SELECT * FROM pages_search",
            "SELECT password_hash FROM credentials", "SELECT token_hash FROM sessions",
            "UPDATE documents SET title='invalid'", "DELETE FROM audit_events",
            "DROP TABLE principals", "ATTACH DATABASE ':memory:' AS other",
            "PRAGMA user_version=5", "PRAGMA foreign_keys=OFF",
        )
        for connection in (admin_database(self.path), sharing_database(self.path, writable=True)):
            with connection as db, auth._transaction(db):
                self.assertEqual(auth.require_session(db, token).principal_id, self.owner)
                for statement in forbidden:
                    with self.subTest(statement=statement), self.assertRaises(sqlite3.DatabaseError):
                        db.execute(statement).fetchall()
        with admin_database(self.path) as db, auth._transaction(db):
            for statement in ("SELECT name FROM workspaces", "SELECT * FROM workspace_memberships",
                              "UPDATE workspaces SET owner_id=NULL"):
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute(statement).fetchall()
        with sharing_database(self.path, writable=True) as db, auth._transaction(db):
            for statement in ("SELECT email FROM users", "UPDATE principals SET global_role='administrator'",
                              "UPDATE credentials SET credential_version=99", "UPDATE sessions SET revoked_at=1",
                              "UPDATE workspaces SET acl_version=99"):
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute(statement).fetchall()

    def test_focus_checks_do_not_extend_idle_timeout(self):
        from unittest.mock import patch
        from villaz_knowledge import auth_sessions as auth
        token = self.client.cookies.get(security.COOKIE)
        with open_scope_database(self.path) as db, auth._transaction(db):
            before = auth.require_session(db, token)
        simulated = before.idle_expires - auth.IDLE_SECONDS + 120
        with patch.object(auth, "_now", return_value=simulated):
            self.call(self.client, "GET", "/auth/session")
            self.call(self.client, "GET", "/me/access-state")
            self.call(self.client, "GET", "/auth/session", headers={"X-VillaZ-CSRF": self.client.headers["X-VillaZ-CSRF"]})
            with open_scope_database(self.path) as db, auth._transaction(db):
                after = auth.require_session(db, token)
            self.assertEqual(before.idle_expires, after.idle_expires)
            self.call(self.client, "GET", f"/pages/{self.page}")
            with open_scope_database(self.path) as db, auth._transaction(db):
                active = auth.require_session(db, token)
            self.assertGreater(active.idle_expires, after.idle_expires)
            self.assertEqual(active.absolute_expires, before.absolute_expires)
