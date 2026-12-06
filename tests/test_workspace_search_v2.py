import unittest

from copy import deepcopy
from unittest.mock import patch

import test_knowledge_api_v2 as base

from villaz_knowledge import authorization as acl

from villaz_knowledge.api.knowledge_v2 import (
    open_scope_database,
)


def conversation(
    identifier="external-001",
    title="Arquitetura sintética",
    text="Mensagem sintética de arquitetura",
):
    return {
        "id": identifier,
        "title": title,
        "create_time": 1000,
        "update_time": 2000,
        "current_node": "node-1",
        "mapping": {
            "node-1": {
                "id": "node-1",
                "parent": None,
                "children": [],
                "message": {
                    "author": {
                        "role": "user",
                    },
                    "content": {
                        "content_type": "text",
                        "parts": [text],
                    },
                },
            },
        },
    }


class WorkspaceSearchTests(unittest.TestCase):

    setUp = base.KnowledgeApiV2Tests.setUp
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call
    grant = base.KnowledgeApiV2Tests.grant
    page_version = base.KnowledgeApiV2Tests.page_version

    def endpoint(self, suffix, workspace=None):
        return (
            f"/workspaces/{workspace or self.workspace}/"
            + suffix
        )

    def import_records(
        self, records, *,
        client=None,
        workspace=None,
        status=200,
    ):
        return self.call(
            client or self.client,
            "POST",
            self.endpoint(
                "conversations/import",
                workspace,
            ),
            status,
            json=records,
        )

    def catalog(
        self, *,
        client=None,
        workspace=None,
        status=200,
        **params,
    ):
        return self.call(
            client or self.client,
            "GET",
            self.endpoint(
                "conversations", workspace
            ),
            status,
            params=params,
        )

    def test_page_search_scope_and_counts(self):
        result = self.call(
            self.client, "GET",
            self.endpoint("search"),
            params={"q": "segredo"},
        )

        self.assertEqual(result["total"], 1)

        self.assertEqual(
            [item["id"] for item in result["items"]],
            [self.page],
        )

        self.call(
            self.peer, "GET",
            self.endpoint("search"),
            404,
            params={"q": "segredo"},
        )

    def test_search_excludes_trashed_pages(self):
        self.call(
            self.client, "POST",
            f"/pages/{self.page}/trash",
            json=self.page_version(),
        )

        result = self.call(
            self.client, "GET",
            self.endpoint("search"),
            params={"q": "segredo"},
        )

        self.assertEqual(
            result,
            {"total": 0, "items": []},
        )

    def test_message_search_scope(self):
        self.import_records([
            conversation(text="isolamento local")
        ])

        self.import_records(
            [
                conversation(
                    text="isolamento privado externo"
                )
            ],
            client=self.peer,
            workspace=self.other_workspace,
        )

        result = self.call(
            self.client, "GET",
            self.endpoint("conversations/search"),
            params={"q": "isolamento"},
        )

        self.assertEqual(result["total"], 1)

        self.assertIn(
            "isolamento local",
            result["items"][0]["excerpt"],
        )

        self.assertNotIn(
            "externo", repr(result)
        )

    def test_catalog_title_content_pagination(self):
        self.import_records([
            conversation(
                "first",
                title="Configuração",
                text="Servidor Linux",
            ),
            conversation(
                "second",
                title="Configuracao adicional",
                text="Servidor Windows",
            ),
        ])

        title_result = self.catalog(
            q="CONFIGURACAO",
            mode="title",
            limit=1,
        )

        self.assertEqual(
            title_result["total"], 2
        )

        self.assertEqual(
            len(title_result["items"]), 1
        )

        content_result = self.catalog(
            q="Linux",
            mode="content",
        )

        self.assertEqual(
            content_result["total"], 1
        )

        self.assertEqual(
            content_result["items"][0]["title"],
            "Configuração",
        )

    def test_catalog_exclusion_filters(self):
        self.import_records([
            conversation()
        ])

        identifier = (
            self.catalog()["items"][0]["id"]
        )

        self.call(
            self.client, "POST",
            f"/pages/{self.page}/conversations/"
            f"{identifier}",
        )

        self.call(
            self.client, "POST",
            f"/projects/{self.project}/conversations/"
            f"{identifier}",
        )

        self.assertEqual(
            self.catalog(
                exclude_page_id=self.page
            )["total"],
            0,
        )

        self.assertEqual(
            self.catalog(
                exclude_project_id=self.project
            )["total"],
            0,
        )

    def test_foreign_exclusion_is_hidden(self):
        for identifier in (
            self.other_page, "missing",
        ):
            self.catalog(
                status=404,
                exclude_page_id=identifier,
            )

        self.catalog(
            client=self.peer,
            workspace=self.other_workspace,
            status=404,
            exclude_project_id=self.project,
        )

    def test_invalid_fts_query(self):
        for suffix in (
            "search",
            "conversations/search",
        ):
            self.call(
                self.client, "GET",
                self.endpoint(suffix),
                422,
                params={"q": '"'},
            )

    def test_import_deduplication_per_workspace(self):
        record = conversation()

        self.assertEqual(
            self.import_records([record]),
            {
                "imported": 1,
                "skipped": 0,
                "conflicts": 0,
            },
        )

        self.assertEqual(
            self.import_records([record]),
            {
                "imported": 0,
                "skipped": 1,
                "conflicts": 0,
            },
        )

        other = self.import_records(
            [record],
            client=self.peer,
            workspace=self.other_workspace,
        )

        self.assertEqual(other["imported"], 1)

        first_id = (
            self.catalog()["items"][0]["id"]
        )

        second_id = self.catalog(
            client=self.peer,
            workspace=self.other_workspace,
        )["items"][0]["id"]

        self.assertNotEqual(first_id, second_id)

    def test_import_conflict_does_not_overwrite(self):
        original = conversation()

        self.import_records([original])

        modified = deepcopy(original)
        modified["title"] = "Título modificado"

        report = self.import_records([modified])

        self.assertEqual(report["conflicts"], 1)

        self.assertEqual(
            self.catalog()["items"][0]["title"],
            original["title"],
        )

    def test_invalid_batch_is_atomic(self):
        self.import_records(
            [
                conversation(),
                {"id": "invalid"},
            ],
            status=422,
        )

        self.assertEqual(
            self.catalog()["total"], 0
        )

    def test_viewer_and_foreign_import_denied(self):
        self.import_records(
            [conversation()],
            client=self.peer,
            status=404,
        )

        self.grant("viewer")

        self.import_records(
            [conversation()],
            client=self.peer,
            status=403,
        )

        self.assertEqual(
            self.catalog()["total"], 0
        )

    def test_import_requires_csrf(self):
        saved_csrf = self.client.headers["X-VillaZ-CSRF"]
        self.client.headers.pop("X-VillaZ-CSRF")

        self.import_records(
            [conversation()],
            status=403,
        )

        self.client.headers["X-VillaZ-CSRF"] = saved_csrf

        self.assertEqual(
            self.catalog()["total"], 0
        )

    def test_duplicate_json_keys_rejected(self):
        self.call(
            self.client, "POST",
            self.endpoint("conversations/import"),
            422,
            content='[{"id":"a","id":"b"}]',
            headers={
                "Content-Type": "application/json",
            },
        )

        self.assertEqual(
            self.catalog()["total"], 0
        )

    def test_import_audit_failure_rolls_back(self):
        with patch.object(
            acl, "_audit",
            side_effect=RuntimeError("synthetic"),
        ):
            self.import_records(
                [conversation()],
                status=503,
            )

        self.assertEqual(
            self.catalog()["total"], 0
        )

        with open_scope_database(self.path) as db:
            for table in (
                "conversations",
                "message_nodes",
                "message_search",
            ):
                self.assertEqual(
                    db.execute(
                        f"SELECT count(*) FROM {table}"
                    ).fetchone()[0],
                    0,
                )


if __name__ == "__main__":
    unittest.main()
