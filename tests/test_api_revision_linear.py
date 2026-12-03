"""Integracao REST do versionamento destrutivo v5."""

import sqlite3
import unittest

from contextlib import closing
from importlib import import_module
from unittest.mock import patch

import test_api_rest as fixtures

from villaz_knowledge import domain_database
from villaz_knowledge.revision_schema import migrate_v4_to_v5


class LinearRevisionApiTests(unittest.TestCase):

    new_client = fixtures.ApiRestTests.new_client
    call = fixtures.ApiRestTests.call
    page = fixtures.ApiRestTests.page
    race = fixtures.ApiRestTests.race
    assert_statuses = fixtures.ApiRestTests.assert_statuses

    def setUp(self):
        fixtures.ApiRestTests.setUp(self)

        self.identifier = self.page(content="Original")
        self.endpoint = f"/pages/{self.identifier}"

        for revision in range(2, 6):
            self.edit(f"Conteudo {revision}")

    def current(self):
        return self.call("GET", self.endpoint)

    def history(self):
        return self.call("GET", self.endpoint + "/revisions")

    def numbers(self):
        return [item["revision"] for item in self.history()]

    def expected(self, page=None):
        page = self.current() if page is None else page

        return {
            "expected_revision": page["revision"],
            "expected_generation": page["generation"],
        }

    def edit(self, content):
        return self.call("PATCH", self.endpoint, json={
            "title": "Pagina de teste",
            "content": content,
            **self.expected(),
        })

    def restore_command(self, revision):
        target = next(
            item for item in self.history()
            if item["revision"] == revision
        )

        return {
            **self.expected(),
            "expected_target_created_at": target["created_at"],
        }

    def restore(self, revision):
        return self.call(
            "POST",
            self.endpoint + f"/revisions/{revision}/restore",
            json=self.restore_command(revision)
        )

    def test_restore_truncates_and_reuses_revision(self):
        restored = self.restore(3)

        self.assertEqual(restored["revision"], 3)
        self.assertEqual(restored["generation"], 6)
        self.assertEqual(restored["content"], "Conteudo 3")
        self.assertEqual(self.numbers(), [1, 2, 3])

        new = self.edit("Nova revisao quatro")

        self.assertEqual(new["revision"], 4)
        self.assertEqual(new["generation"], 7)
        self.assertEqual(self.numbers(), [1, 2, 3, 4])

    def test_stale_editor_cannot_overwrite_reused_revision(self):
        stale = self.current()

        self.restore(3)
        self.edit("Nova quatro")
        self.edit("Nova cinco")

        self.call("PATCH", self.endpoint, 409, json={
            "title": "Obsoleto",
            "content": "Nao sobrescrever",
            **self.expected(stale),
        })

        self.assertEqual(
            self.current()["content"], "Nova cinco"
        )

    def test_restore_requires_target_identity(self):
        path = self.endpoint + "/revisions/3/restore"

        self.call("POST", path, 422, json=self.expected())

        self.call("POST", path, 409, json={
            **self.expected(),
            "expected_target_created_at": "obsoleto",
        })

        self.assertEqual(self.numbers(), [1, 2, 3, 4, 5])

    def test_concurrent_restore_has_single_winner(self):
        operation = (
            "POST",
            self.endpoint + "/revisions/3/restore",
            self.restore_command(3),
        )

        responses = self.race(operation, operation)

        self.assert_statuses(responses, 200, 409)
        self.assertEqual(self.numbers(), [1, 2, 3])

    def test_missing_generation_does_not_allow_edit(self):
        self.call("PATCH", self.endpoint, 409, json={
            "title": "Obsoleto",
            "content": "Invalido",
            "expected_revision": 5,
        })

        self.assertEqual(self.numbers(), [1, 2, 3, 4, 5])

    def test_trash_recovery_uses_generation(self):
        trashed = self.call(
            "POST", self.endpoint + "/trash",
            json=self.expected()
        )

        management = self.call(
            "GET", f"/workspaces/{self.workspace}/management"
        )

        node = next(
            item for item in management["pages"]
            if item["id"] == self.identifier
        )

        self.assertEqual(node["status"], "trashed")
        self.assertEqual(
            node["generation"], trashed["generation"]
        )

        self.call("POST", self.endpoint + "/restore", 409, json={
            "expected_revision": node["revision"],
            "expected_generation": node["generation"] - 1,
        })

        recovered = self.call(
            "POST", self.endpoint + "/restore",
            json=self.expected(node)
        )

        self.assertEqual(recovered["status"], "active")
        self.assertEqual(recovered["content"], "Conteudo 5")
        self.assertEqual(self.numbers(), list(range(1, 8)))


if __name__ == "__main__":
    unittest.main()
