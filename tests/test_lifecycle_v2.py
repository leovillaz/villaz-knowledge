import sqlite3
import unittest

import test_knowledge_api_v2 as base
import test_knowledge_links_v2 as management

from villaz_knowledge import authorization as acl, lifecycle
from villaz_knowledge.api.knowledge_v2 import open_scope_database
from villaz_knowledge.content_database import content_database


class LifecycleApiTests(unittest.TestCase):
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call
    grant = base.KnowledgeApiV2Tests.grant
    new_page = management.ManagementApiTests.new_page

    def setUp(self):
        base.KnowledgeApiV2Tests.setUp(self)
        lifecycle.migrate_candidate(self.path)
        self.call(self.client, "POST", "/auth/reauthenticate", json={"password": base.PASSWORD})

    def path_for(self, operation):
        return f"/workspaces/{self.workspace}/lifecycle/{operation}"

    def preview(self, operation, page=None, *, client=None, status=200):
        return self.call(
            client or self.client, "GET", self.path_for(operation), status,
            params={"page_id": page} if page else {},
        )

    def commit(self, operation, preview, confirmation="", *, status=200):
        return self.call(self.client, "POST", self.path_for(operation), status, json={
            "page_id": preview["page_id"],
            "fingerprint": preview["fingerprint"],
            "expected_acl_version": preview["acl_version"],
            "confirmation": confirmation,
        })

    def test_workspace_roundtrip_respects_membership_and_versions(self):
        self.grant(acl.WorkspaceRole.EDITOR)
        self.preview("workspace-trash", client=self.peer, status=403)
        plan = self.preview("workspace-trash")
        self.assertEqual(plan["impact"]["active_pages"], 1)
        self.assertEqual(plan["impact"]["members"], 1)
        self.new_page()
        self.commit("workspace-trash", plan, plan["workspace_name"], status=409)
        plan = self.preview("workspace-trash")
        self.commit("workspace-trash", plan, "incorreto", status=409)
        self.commit("workspace-trash", plan, plan["workspace_name"])
        self.call(self.peer, "GET", f"/workspaces/{self.workspace}/pages", 404)
        self.call(self.client, "GET", f"/pages/{self.page}", 404)
        self.assertEqual(self.call(self.peer, "GET", "/trashed-workspaces"), [])
        self.assertEqual(self.call(self.client, "GET", "/trashed-workspaces")[0]["id"], self.workspace)
        restore = self.preview("workspace-restore")
        self.assertGreater(restore["acl_version"], plan["acl_version"])
        self.commit("workspace-restore", restore)
        self.call(self.peer, "GET", f"/pages/{self.page}")
        self.call(self.peer, "GET", f"/pages/{self.other_page}")

    def test_restore_recovers_only_the_selected_discard_batch(self):
        child = self.new_page(self.page)
        previous = self.new_page(child)
        self.commit("page-trash", self.preview("page-trash", previous))
        plan = self.preview("page-trash", self.page)
        self.assertEqual(plan["impact"]["pages"], 2)
        self.new_page(child)
        self.commit("page-trash", plan, status=409)
        self.commit("page-trash", self.preview("page-trash", self.page))
        restore = self.preview("page-restore", self.page)
        self.assertEqual(restore["impact"]["pages"], 3)
        self.commit("page-restore", restore)
        self.call(self.client, "GET", f"/pages/{previous}", 404)
        restored = self.call(self.client, "GET", f"/pages/{child}")
        self.assertEqual(restored["parent_id"], self.page)
        self.assertGreater(restored["revision"], 1)

    def test_owner_expunge_removes_only_trash_and_protects_revisions(self):
        survivor = self.new_page()
        child = self.new_page(self.page)
        self.grant(acl.WorkspaceRole.EDITOR)
        self.commit("page-trash", self.preview("page-trash", self.page))
        self.preview("page-purge", self.page, client=self.peer, status=403)
        purge = self.preview("page-purge", self.page)
        self.assertEqual(purge["impact"]["pages"], 2)
        self.commit("page-purge", purge, status=409)
        with content_database(self.path, writable=True) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM document_revisions WHERE document_id=?", (self.page,))
        self.commit("page-purge", purge, "EXCLUIR")
        with open_scope_database(self.path) as db:
            for table in ("documents", "pages", "document_revisions", "document_generations", "pages_search"):
                column = "id" if table == "documents" else "document_id"
                self.assertIsNone(db.execute(
                    f"SELECT 1 FROM {table} WHERE {column} IN (?, ?)", (self.page, child),
                ).fetchone())
            self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
        self.call(self.client, "GET", f"/pages/{survivor}")
        self.call(self.peer, "GET", f"/pages/{self.other_page}")
        self.commit("trash-empty", self.preview("trash-empty"), "EXCLUIR", status=409)
        for page in (self.new_page(), self.new_page()):
            self.commit("page-trash", self.preview("page-trash", page))
        empty = self.preview("trash-empty")
        self.assertEqual(empty["impact"]["pages"], 2)
        self.commit("trash-empty", empty, "EXCLUIR")
        self.assertEqual(self.preview("trash-empty")["impact"]["pages"], 0)
        self.call(self.client, "GET", f"/pages/{survivor}")
