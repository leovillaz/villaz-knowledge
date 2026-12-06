import unittest

from uuid import uuid4
from unittest.mock import patch

import test_knowledge_api_v2 as base

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
)

from villaz_knowledge.api.knowledge_v2 import (
    open_scope_database,
)


class ManagementApiTests(unittest.TestCase):

    # Reutiliza a fixture, sem repetir os testes C1.
    setUp = base.KnowledgeApiV2Tests.setUp
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call
    grant = base.KnowledgeApiV2Tests.grant
    page_version = base.KnowledgeApiV2Tests.page_version

    def new_page(self, parent=None):
        return self.call(
            self.client, "POST",
            f"/workspaces/{self.workspace}/pages",
            201,
            json={
                "title": "Página sintética",
                "parent_id": parent,
            },
        )["document_id"]

    def new_workspace(self):
        return self.call(
            self.client, "POST", "/workspaces",
            201,
            json={"name": str(uuid4())},
        )["id"]

    def new_tag(self, workspace=None, client=None):
        return self.call(
            client or self.client, "POST",
            f"/workspaces/{workspace or self.workspace}/tags",
            201,
            json={"name": str(uuid4())},
        )["id"]

    def new_conversation(self, workspace):
        identifier = str(uuid4())

        with open_scope_database(self.path) as db:
            with auth._transaction(db):
                db.execute("""
                    INSERT INTO conversations (
                        id, title, current_node_id,
                        raw_json, workspace_id,
                        source, external_id
                    )
                    VALUES (?, 'Conversa sintética',
                            'node', '{}', ?, 'chatgpt', ?)
                """, (
                    identifier, workspace, identifier,
                ))

                db.execute("""
                    INSERT INTO message_nodes (
                        conversation_id, node_id,
                        role, content_type, text_content
                    )
                    VALUES (?, 'node', 'user',
                            'text', 'Mensagem sintética')
                """, (identifier,))

        return identifier

    def test_tag_link_and_unlink(self):
        tag = self.new_tag()
        path = f"/pages/{self.page}/tags"

        self.call(
            self.client, "POST", f"{path}/{tag}"
        )

        rows = self.call(
            self.client, "GET", path
        )

        self.assertEqual(rows[0]["id"], tag)

        self.call(
            self.client, "DELETE", f"{path}/{tag}"
        )

        self.assertEqual(
            self.call(self.client, "GET", path),
            [],
        )

    def test_private_and_foreign_tags_are_hidden(self):
        foreign = self.new_tag(
            self.other_workspace, self.peer
        )

        for identifier in (foreign, "missing"):
            self.call(
                self.client, "POST",
                f"/pages/{self.page}/tags/{identifier}",
                404,
            )

        self.call(
            self.peer, "GET",
            f"/workspaces/{self.workspace}/tags",
            404,
        )

    def test_references_and_backlinks(self):
        target = self.new_page()

        path = (
            f"/pages/{self.page}/references/{target}"
        )

        self.call(self.client, "POST", path)

        result = self.call(
            self.client, "GET",
            f"/pages/{target}/references",
        )

        self.assertEqual(
            result["backlinks"][0]["id"],
            self.page,
        )

        self.call(self.client, "DELETE", path)

        self.call(
            self.client, "POST",
            f"/pages/{self.page}/references/{self.other_page}",
            404,
        )

    def test_viewer_cannot_manage_relationships(self):
        tag = self.new_tag()
        self.grant("viewer")

        self.call(
            self.peer, "GET",
            f"/pages/{self.page}/tags",
        )

        self.call(
            self.peer, "POST",
            f"/pages/{self.page}/tags/{tag}",
            403,
        )

        self.call(
            self.peer, "GET",
            f"/workspaces/{self.workspace}/management",
            403,
        )

    def test_conversation_catalog_and_details(self):
        own = self.new_conversation(self.workspace)

        foreign = self.new_conversation(
            self.other_workspace
        )

        path = (
            f"/workspaces/{self.workspace}/conversations"
        )

        catalog = self.call(
            self.client, "GET", path
        )

        self.assertEqual(catalog["total"], 1)

        self.assertEqual(
            catalog["items"][0]["id"], own
        )

        detail = self.call(
            self.client, "GET",
            f"/conversations/{own}",
        )

        self.assertEqual(
            detail["paths"][0][0]["text_content"],
            "Mensagem sintética",
        )

        self.call(
            self.client, "GET",
            f"/conversations/{foreign}", 404,
        )

    def test_conversation_links_are_scoped(self):
        own = self.new_conversation(self.workspace)

        foreign = self.new_conversation(
            self.other_workspace
        )

        for prefix in (
            f"/pages/{self.page}/conversations",
            f"/projects/{self.project}/conversations",
        ):
            self.call(
                self.client, "POST",
                f"{prefix}/{own}",
            )

            for method in ("POST", "DELETE"):
                self.call(
                    self.client, method,
                    f"{prefix}/{foreign}", 404,
                )

            self.call(
                self.client, "DELETE",
                f"{prefix}/{own}",
            )

    def test_page_project_unlink_preserves_history(self):
        self.call(
            self.client, "PATCH",
            f"/pages/{self.page}/project",
            json={
                **self.page_version(),
                "project_id": None,
            },
        )

        result = self.call(
            self.client, "GET",
            f"/pages/{self.page}/revisions",
        )

        self.assertEqual(
            result["items"][0]["project_id"],
            self.project,
        )

        self.assertIsNone(
            result["items"][-1]["project_id"]
        )

    def test_move_increments_generation(self):
        parent = self.new_page()

        page = self.call(
            self.client, "GET",
            f"/pages/{self.page}",
        )

        body = {
            **self.page_version(),
            "expected_parent_id": page["parent_id"],
            "expected_position": page["position"],
            "parent_id": parent,
            "position": 0,
        }

        path = f"/pages/{self.page}/move"

        moved = self.call(
            self.client, "POST", path, json=body
        )

        self.assertEqual(moved["parent_id"], parent)

        self.assertGreater(
            moved["generation"],
            page["generation"],
        )

        self.call(
            self.client, "POST", path, 409,
            json=body,
        )

    def test_move_rejects_foreign_parent(self):
        page = self.call(
            self.client, "GET",
            f"/pages/{self.page}",
        )

        self.call(
            self.client, "POST",
            f"/pages/{self.page}/move", 404,
            json={
                **self.page_version(),
                "expected_parent_id": page["parent_id"],
                "expected_position": page["position"],
                "parent_id": self.other_page,
                "position": 0,
            },
        )

    def test_recover_with_new_parent(self):
        parent = self.new_page()

        self.call(
            self.client, "POST",
            f"/pages/{self.page}/trash",
            json=self.page_version(),
        )

        management = self.call(
            self.client, "GET",
            f"/workspaces/{self.workspace}/management",
        )

        page = next(
            row for row in management["pages"]
            if row["id"] == self.page
        )

        self.assertEqual(page["status"], "trashed")

        result = self.call(
            self.client, "POST",
            f"/pages/{self.page}/restore",
            json={
                "expected_workspace_id": self.workspace,
                "expected_acl_version": (
                    management["acl_version"]
                ),
                "expected_revision": page["revision"],
                "expected_generation": page["generation"],
                "parent_id": parent,
            },
        )

        self.assertEqual(result["status"], "active")
        self.assertEqual(result["parent_id"], parent)

    def test_transfer_requires_both_owners(self):
        page = self.new_page()

        self.call(
            self.client, "GET",
            f"/pages/{page}/transfer-preview",
            404,
            params={
                "workspace_id": self.other_workspace
            },
        )

    def test_transfer_blocks_historical_project(self):
        self.call(
            self.client, "PATCH",
            f"/pages/{self.page}/project",
            json={
                **self.page_version(),
                "project_id": None,
            },
        )

        destination = self.new_workspace()

        self.call(
            self.client, "GET",
            f"/pages/{self.page}/transfer-preview",
            409,
            params={"workspace_id": destination},
        )

    def test_transfer_preserves_subtree(self):
        root = self.new_page()
        child = self.new_page(root)

        destination = self.new_workspace()

        preview = self.call(
            self.client, "GET",
            f"/pages/{root}/transfer-preview",
            params={"workspace_id": destination},
        )

        self.assertEqual(
            preview["confirmed_count"], 2
        )

        self.call(
            self.client, "POST",
            f"/pages/{root}/transfer",
            json=preview,
        )

        result = self.call(
            self.client, "GET",
            f"/pages/{child}",
        )

        self.assertEqual(
            result["workspace_id"], destination
        )

        self.assertEqual(
            result["parent_id"], root
        )

        with open_scope_database(self.path) as db:
            self.assertEqual(
                db.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall(),
                [],
            )

    def test_transfer_rejects_stale_preview(self):
        root = self.new_page()
        destination = self.new_workspace()

        preview = self.call(
            self.client, "GET",
            f"/pages/{root}/transfer-preview",
            params={"workspace_id": destination},
        )

        self.new_page(root)

        self.call(
            self.client, "POST",
            f"/pages/{root}/transfer", 409,
            json=preview,
        )

    def test_transfer_rolls_back_on_audit_failure(self):
        root = self.new_page()
        destination = self.new_workspace()

        preview = self.call(
            self.client, "GET",
            f"/pages/{root}/transfer-preview",
            params={"workspace_id": destination},
        )

        with patch.object(
            acl, "_audit",
            side_effect=RuntimeError("synthetic"),
        ):
            self.call(
                self.client, "POST",
                f"/pages/{root}/transfer", 503,
                json=preview,
            )

        current = self.call(
            self.client, "GET", f"/pages/{root}"
        )

        self.assertEqual(
            current["workspace_id"],
            self.workspace,
        )

        self.assertEqual(
            current["generation"],
            preview["expected_generation"],
        )


if __name__ == "__main__":
    unittest.main()
