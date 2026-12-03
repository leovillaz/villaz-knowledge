"""Integração REST com autenticação e bancos SQLite temporários."""

import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

if not all(find_spec(name) for name in ("fastapi", "argon2", "uvicorn", "httpx2")):
    raise unittest.SkipTest("Instale os extras api e test para executar os testes REST.")

from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from test_api_auth import ORIGIN, PASSWORD
from villaz_knowledge.api import write
from villaz_knowledge.api.http import DEFAULT_BODY_LIMIT, LOGIN_BODY_LIMIT
from villaz_knowledge.api.main import app
from villaz_knowledge.auth import provision
from villaz_knowledge.domain_database import open_domain_database
from villaz_knowledge.storage import open_database


class ApiRestTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "knowledge.sqlite3"
        auth_path = root / "auth.sqlite3"
        with closing(open_database(self.path)) as db, db:
            self.workspace, = db.execute("SELECT id FROM workspaces").fetchone()
            db.executemany(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("older", "Anterior", 1, 2, None, "{}"),
                    ("sample", "Conversa sintética", 3, 4, "branch", '{"fixture":true}'),
                ],
            )
            db.executemany(
                "INSERT INTO message_nodes VALUES ('sample', ?, ?, ?, ?, 'text', ?)",
                [
                    ("root", None, 0, "user", "Pergunta sintética"),
                    ("first", "root", 0, "assistant", "Primeira resposta"),
                    ("branch", "root", 1, "assistant", "Ramo alternativo"),
                ],
            )

        provision(auth_path, PASSWORD)
        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_ENV": "dev",
            "VILLAZ_DATABASE": str(self.path),
            "VILLAZ_AUTH_DATABASE": str(auth_path),
            "VILLAZ_AUTH_ORIGIN": ORIGIN,
            "VILLAZ_AUTH_ALLOW_HTTP": "1",
        }))
        self.enterContext(patch.object(write, "DEV_ROOT", root))
        self.client = self.enterContext(self.new_client())
        login = self.call("POST", "/auth/login", 200, json={"password": PASSWORD})
        self.client.headers["X-VillaZ-CSRF"] = login["csrf_token"]

    def new_client(self):
        return TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 12345),
                          headers={"Origin": ORIGIN}, follow_redirects=False)

    def call(self, method, path, status=200, **kwargs):
        response = self.client.request(method, "/api/v1" + path, **kwargs)
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def page(self, title="Página sintética", parent=None, workspace=None, content=""):
        return self.call("POST", f"/workspaces/{workspace or self.workspace}/pages", 201,
                         json={"title": title, "parent_id": parent, "content": content})["document_id"]

    def move_request(self, *, parent=None, position=0, expected_position, expected_parent=None, workspace=None):
        return {
            "parent_id": parent,
            "position": position,
            "expected_workspace_id": workspace or self.workspace,
            "expected_parent_id": expected_parent,
            "expected_position": expected_position,
        }

    def project(self):
        return self.call("POST", "/projects", 201, json={"name": "Projeto sintético"})["id"]

    def race(self, *operations):
        barrier = Barrier(len(operations))

        def run(operation):
            method, path, body = operation
            with self.new_client() as client:
                client.cookies.update(self.client.cookies)
                client.headers["X-VillaZ-CSRF"] = self.client.headers["X-VillaZ-CSRF"]
                barrier.wait(timeout=10)
                return client.request(method, "/api/v1" + path, json=body)

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            return list(pool.map(run, operations))

    def assert_statuses(self, responses, *statuses):
        self.assertCountEqual([response.status_code for response in responses], statuses,
                              [response.text for response in responses])

    def test_workspaces_normalize_validate_and_create_concurrently(self):
        self.assertIn(self.workspace, [row["id"] for row in self.call("GET", "/workspaces")])
        self.call("POST", "/workspaces", 422, json={"name": "   "})
        self.call("POST", "/workspaces", 422, json={"name": "X" * 201})
        responses = self.race(
            ("POST", "/workspaces", {"name": " Cafe\u0301 "}),
            ("POST", "/workspaces", {"name": "CAFÉ"}),
        )
        self.assert_statuses(responses, 201, 409)
        winner = next(response.json() for response in responses if response.status_code == 201)
        self.assertEqual(winner["name"].casefold(), "café")
        self.assertIn(winner, self.call("GET", "/workspaces"))

    def test_workspace_rename_and_delete_preserve_dependencies(self):
        target = self.call("POST", "/workspaces", 201, json={"name": "Rascunhos"})
        path = f"/workspaces/{target['id']}"
        page = self.page(workspace=target["id"])
        self.call("POST", f"/pages/{page}/conversations/sample")
        renamed = self.call("PATCH", path, json={"name": " Cafe\u0301 ", "expected_name": "Rascunhos"})
        self.assertEqual(renamed, {"id": target["id"], "name": "Café"})
        self.call("PATCH", path, 409, json={"name": "Principal", "expected_name": "Café"})
        self.call("PATCH", path, 409, json={"name": "Outro", "expected_name": "Rascunhos"})
        self.assertEqual(self.call("GET", f"/pages/{page}")["workspace_id"], target["id"])
        self.assertEqual(self.call("GET", f"/pages/{page}/conversations")[0]["id"], "sample")
        self.call("DELETE", path, 409, json={"confirmation": "Café"})
        self.call("POST", f"/pages/{page}/trash", json={"expected_revision": 1, "expected_generation": 1})
        self.call("DELETE", path, 409, json={"confirmation": "Café"})
        self.call("DELETE", path, 409, json={"confirmation": "Rascunhos"})

        empty = f"/workspaces/{self.workspace}"
        self.call("POST", empty + "/tags", 201, json={"name": "Preservar"})
        refused = self.call("DELETE", empty, 409, json={"confirmation": "Principal"})
        self.assertIn("tags", refused["detail"])
        self.assertEqual(self.call("GET", empty + "/tags")[0]["name"], "Preservar")

    def test_delete_last_workspace_and_recreate(self):
        path = f"/workspaces/{self.workspace}"
        self.call("DELETE", path, 409, json={"confirmation": "principal"})
        self.call("DELETE", path, json={"confirmation": "Principal"})
        self.assertEqual(self.call("GET", "/workspaces"), [])
        self.call("GET", path + "/pages", 404)
        replacement = self.call("POST", "/workspaces", 201, json={"name": "Principal"})
        self.page(workspace=replacement["id"])

    def test_delete_workspace_races_with_page_creation(self):
        path = f"/workspaces/{self.workspace}"
        delete, create = self.race(
            ("DELETE", path, {"confirmation": "Principal"}),
            ("POST", path + "/pages", {"title": "Preservar"}),
        )
        self.assertIn((delete.status_code, create.status_code), {(200, 404), (409, 201)})

    def test_transfer_preserves_tree_trash_references_projects_and_fts(self):
        destination = self.call("POST", "/workspaces", 201, json={"name": "Destino"})["id"]
        previous = self.page("Já no destino", workspace=destination)
        parent = self.page("Pai que fica")
        root = self.page("Subárvore", parent=parent, content="Marcador catavento")
        sibling = self.page("Irmã que fica", parent=parent)
        child = self.page("Filha ativa", parent=root)
        trashed = self.page("Filha na lixeira", parent=root)
        self.call("POST", f"/pages/{root}/references/{child}")
        self.call("POST", f"/pages/{root}/conversations/sample")
        project = self.project()
        self.call("PATCH", f"/pages/{root}/project", json={"project_id": project, "expected_revision": 1, "expected_generation": 1})
        self.call("POST", f"/pages/{trashed}/trash", json={"expected_revision": 1, "expected_generation": 1})

        path = f"/pages/{root}/transfer"
        command = {"workspace_id": destination, "expected_workspace_id": self.workspace,
                   "expected_parent_id": parent, "expected_position": 0}
        self.call("POST", path, 409, json={**command, "expected_position": 1})
        moved = self.call("POST", path, json=command)
        self.assertEqual((moved["workspace_id"], moved["parent_id"], moved["project_id"], moved["revision"]),
                         (destination, None, project, 2))
        self.call("POST", path, 409, json=command)
        dst = self.call("GET", f"/workspaces/{destination}/management")["pages"]
        self.assertEqual({n["id"]: (n["parent_id"], n["position"], n["status"]) for n in dst}, {
            previous: (None, 0, "active"), root: (None, 1, "active"),
            child: (root, 0, "active"), trashed: (root, 1, "trashed"),
        })
        self.assertEqual(self.call("GET", f"/pages/{sibling}")["position"], 0)
        self.assertEqual(self.call("GET", f"/pages/{child}/references")["backlinks"][0]["id"], root)
        self.assertEqual(self.call("GET", f"/pages/{root}/conversations")[0]["id"], "sample")
        self.assertEqual(self.call("GET", "/search", params={"workspace_id": self.workspace, "q": "catavento"}), [])
        self.assertEqual(self.call("GET", "/search", params={"workspace_id": destination, "q": "catavento"})[0]["id"], root)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_transfer_linked_leaf_without_references(self):
        destination = self.call("POST", "/workspaces", 201, json={"name": "Destino"})["id"]
        self.page("Irmã que fica")
        moving = self.page("Mover", content="Palavra catavento")
        self.call("POST", f"/pages/{moving}/conversations/sample")
        command = {"workspace_id": destination, "expected_workspace_id": self.workspace,
                   "expected_parent_id": None, "expected_position": 1}
        moved = self.call("POST", f"/pages/{moving}/transfer", json=command)
        self.assertEqual((moved["workspace_id"], moved["position"]), (destination, 0))
        self.assertEqual(self.call("GET", f"/pages/{moving}/conversations")[0]["id"], "sample")

    def test_transfer_blocks_scoped_tags_and_backlinks(self):
        destination = self.call("POST", "/workspaces", 201, json={"name": "Destino"})["id"]
        root, external = self.page("Mover"), self.page("Fica")
        child = self.page("Filha", parent=root)
        path = f"/pages/{root}/transfer"
        command = {"workspace_id": destination, "expected_workspace_id": self.workspace,
                   "expected_parent_id": None, "expected_position": 0}
        self.call("POST", f"/pages/{external}/references/{child}")
        refused = self.call("POST", path, 409, json=command)
        self.assertIn("backlinks", refused["detail"])
        self.call("DELETE", f"/pages/{external}/references/{child}")
        tag = self.call("POST", f"/workspaces/{self.workspace}/tags", 201, json={"name": "Mantenha"})
        self.call("POST", f"/pages/{child}/tags/{tag['id']}")
        refused = self.call("POST", path, 409, json=command)
        self.assertIn("tags", refused["detail"])
        self.assertEqual(self.call("GET", f"/pages/{child}")["workspace_id"], self.workspace)
        self.assertEqual(self.call("GET", f"/pages/{child}/tags"), [tag])

    def test_create_read_edit_search_and_persist_page(self):
        root = self.page(content="Conteúdo original")
        child = self.page("Filha sintética", parent=root)
        data = self.call("GET", f"/workspaces/{self.workspace}/pages")
        self.assertEqual({item["id"]: item["parent_id"] for item in data}, {root: None, child: root})
        saved = self.call("PATCH", f"/pages/{root}", json={
            "title": "Título revisto", "content": "Marcador trovão", "expected_revision": 1, "expected_generation": 1,
        })
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(self.call("GET", f"/pages/{root}"), saved)
        results = self.call("GET", "/search", params={"workspace_id": self.workspace, "q": "trovao"})
        self.assertEqual([row["id"] for row in results], [root])
        self.call("GET", "/search", 422, params={"workspace_id": self.workspace, "q": '"'})
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT title, revision FROM documents WHERE id=?", (root,)).fetchone(),
                             ("Título revisto", 2))

    def test_concurrent_edits_and_revision_restores(self):
        page = self.page(content="Inicial")
        path = f"/pages/{page}"
        updates = [("PATCH", path, {"title": "Edição", "content": text, "expected_revision": 1, "expected_generation": 1})
                   for text in ("Primeiro texto", "Segundo texto")]
        responses = self.race(*updates)
        self.assert_statuses(responses, 200, 409)
        winning_edit = next(response.json() for response in responses if response.status_code == 200)
        self.assertEqual(self.call("GET", path), winning_edit)
        target = self.call("GET", path + "/revisions")[0]
        restore = ("POST", path + "/revisions/1/restore", {
            "expected_revision": 2,
            "expected_generation": 2,
            "expected_target_created_at": target["created_at"],
        })
        self.assert_statuses(self.race(restore, restore), 200, 409)
        history = self.call("GET", path + "/revisions")
        self.assertEqual([item["revision"] for item in history], [1])
        self.assertEqual([item["content"] for item in history], ["Inicial"])
        self.call("POST", path + "/revisions/99/restore", 404, json={
            "expected_revision": 1,
            "expected_generation": 3,
            "expected_target_created_at": "inexistente",
        })

    def test_move_order_cycle_and_invalid_parents(self):
        a, b, c = (self.page(title) for title in ("A", "B", "C"))
        child = self.page("Filha", parent=a)
        other = self.call("POST", "/workspaces", 201, json={"name": "Outro"})["id"]
        foreign = self.page(workspace=other)

        self.call("POST", f"/pages/{c}/move", json=self.move_request(expected_position=2))
        nodes = self.call("GET", f"/workspaces/{self.workspace}/pages")
        self.assertEqual([(node["id"], node["position"]) for node in nodes if node["parent_id"] is None],
                         [(c, 0), (a, 1), (b, 2)])
        move_a = f"/pages/{a}/move"
        self.call("POST", move_a, 422, json=self.move_request(parent=child, expected_position=1))
        self.call("POST", move_a, 422, json=self.move_request(parent=foreign, expected_position=1))
        self.call("POST", move_a, 404, json=self.move_request(parent="ausente", expected_position=1))
        self.call("POST", move_a, 422, json=self.move_request(position=99, expected_position=1))
        self.call("POST", f"/workspaces/{self.workspace}/pages", 422, json={"title": "Inválida", "parent_id": foreign})

    def test_concurrent_moves_validate_location_and_cycle_inside_transaction(self):
        a, b, c = (self.page(title) for title in ("A", "B", "C"))
        move_a = f"/pages/{a}/move"
        self.assert_statuses(self.race(
            ("POST", move_a, self.move_request(parent=b, expected_position=0)),
            ("POST", move_a, self.move_request(parent=c, expected_position=0)),
        ), 200, 409)
        left, right = self.page("Grupo A"), self.page("Grupo B")
        x, y = self.page("X", parent=left), self.page("Y", parent=right)
        self.assert_statuses(self.race(
            ("POST", f"/pages/{x}/move", self.move_request(parent=y, expected_position=0, expected_parent=left)),
            ("POST", f"/pages/{y}/move", self.move_request(parent=x, expected_position=0, expected_parent=right)),
        ), 200, 422)

    def test_stale_move_does_not_reorder_transferred_page_in_destination(self):
        destination = self.call("POST", "/workspaces", 201, json={"name": "Destino"})["id"]
        self.page("Raiz da origem")
        moving = self.page("Mover")
        sibling = self.page("Raiz do destino", workspace=destination)
        move_path = f"/pages/{moving}/move"
        stale = self.move_request(expected_position=1)
        self.call("POST", f"/pages/{moving}/transfer", json={
            "workspace_id": destination,
            "expected_workspace_id": self.workspace,
            "expected_parent_id": None,
            "expected_position": 1,
        })

        self.call("POST", move_path, 422, json={
            "parent_id": None, "position": 0, "expected_parent_id": None, "expected_position": 1,
        })
        self.call("POST", move_path, 409, json=stale)
        listing = f"/workspaces/{destination}/pages"
        self.assertEqual([(node["id"], node["position"]) for node in self.call("GET", listing)],
                         [(sibling, 0), (moving, 1)])
        self.call("POST", move_path, json=self.move_request(expected_position=1, workspace=destination))
        self.assertEqual([(node["id"], node["position"]) for node in self.call("GET", listing)],
                         [(moving, 0), (sibling, 1)])

    def test_tags_references_backlinks_and_isolation(self):
        a, b = self.page("Origem"), self.page("Destino")
        other = self.call("POST", "/workspaces", 201, json={"name": "Isolado"})["id"]
        c = self.page(workspace=other)
        tag_path = f"/workspaces/{self.workspace}/tags"
        responses = self.race(("POST", tag_path, {"name": " Café "}), ("POST", tag_path, {"name": "CAFE\u0301"}))
        self.assert_statuses(responses, 201, 409)
        tag = next(response.json() for response in responses if response.status_code == 201)
        tag_link = f"/pages/{a}/tags/{tag['id']}"
        self.assert_statuses(self.race(("POST", tag_link, None), ("POST", tag_link, None)), 200, 409)
        self.assertEqual(self.call("GET", f"/pages/{a}/tags"), [tag])
        self.call("POST", f"/pages/{c}/tags/{tag['id']}", 422)
        self.call("POST", f"/pages/{a}/tags/ausente", 404)
        self.call("DELETE", tag_link)
        self.assertEqual(self.call("GET", f"/pages/{a}/tags"), [])
        self.call("DELETE", tag_link, 404)

        ref = f"/pages/{a}/references/{b}"
        self.assert_statuses(self.race(("POST", ref, None), ("POST", ref, None)), 200, 409)
        self.assertEqual(self.call("GET", f"/pages/{a}/references")["references"], [{"id": b, "title": "Destino"}])
        self.assertEqual(self.call("GET", f"/pages/{b}/references")["backlinks"], [{"id": a, "title": "Origem"}])
        self.call("POST", f"/pages/{a}/references/{c}", 422)
        self.call("POST", f"/pages/{a}/references/{a}", 422)
        self.call("POST", f"/pages/{a}/references/ausente", 404)
        self.call("DELETE", ref)
        self.assertEqual(self.call("GET", f"/pages/{b}/references")["backlinks"], [])

    def test_trash_restore_with_unavailable_parent_and_management(self):
        parent = self.page("Pai")
        child = self.page("Filha", parent=parent)
        self.call("POST", f"/pages/{parent}/trash", 422, json={"expected_revision": 1, "expected_generation": 1})
        for identifier in (child, parent):
            self.call("POST", f"/pages/{identifier}/trash", json={"expected_revision": 1, "expected_generation": 1})
            self.call("GET", f"/pages/{identifier}", 404)
        nodes = self.call("GET", f"/workspaces/{self.workspace}/management")["pages"]
        self.assertEqual({(node["status"], node["revision"]) for node in nodes}, {("trashed", 2)})
        self.call("POST", f"/pages/{child}/restore", 422, json={"expected_revision": 2, "expected_generation": 2})
        destination = self.page("Novo pai")
        self.call("POST", f"/pages/{child}/restore", 409, json={"expected_revision": 1, "expected_generation": 1, "parent_id": destination})
        recovered = self.call("POST", f"/pages/{child}/restore",
                              json={"expected_revision": 2, "expected_generation": 2, "parent_id": destination})
        self.assertEqual((recovered["parent_id"], recovered["status"], recovered["revision"]),
                         (destination, "active", 3))
        self.call("POST", f"/pages/{parent}/restore", json={"expected_revision": 2, "expected_generation": 2})

    def test_trash_serializes_with_edit_and_with_moving_child(self):
        parent = self.page("Pai")
        path = f"/pages/{parent}"
        responses = self.race(
            ("POST", path + "/trash", {"expected_revision": 1, "expected_generation": 1}),
            ("PATCH", path, {"title": "Editada", "content": "", "expected_revision": 1, "expected_generation": 1}),
        )
        self.assert_statuses(responses, 200, 409)
        if responses[0].status_code == 200:
            self.call("POST", path + "/restore", json={"expected_revision": 2, "expected_generation": 2})
        revision = self.call("GET", path)["revision"]
        child = self.page("Candidata")
        responses = self.race(
            ("POST", path + "/trash", {"expected_revision": revision, "expected_generation": revision}),
            ("POST", f"/pages/{child}/move", self.move_request(parent=parent, expected_position=1)),
        )
        self.assert_statuses(responses, 200, 422)
        self.assertEqual(self.call("GET", f"/pages/{child}")["parent_id"],
                         parent if responses[1].status_code == 200 else None)

    def test_trash_serializes_with_unlink(self):
        page = self.page()
        path = f"/pages/{page}"
        link = f"{path}/conversations/sample"
        self.call("POST", link)
        trashed, unlinked = self.race(
            ("POST", path + "/trash", {"expected_revision": 1, "expected_generation": 1}),
            ("DELETE", link, None),
        )
        self.assertEqual(trashed.status_code, 200, trashed.text)
        self.assertIn(unlinked.status_code, (200, 409), unlinked.text)
        self.call("POST", path + "/restore", json={"expected_revision": 2, "expected_generation": 2})
        sources = self.call("GET", path + "/conversations")
        self.assertEqual(bool(sources), unlinked.status_code == 409)

    def test_project_lifecycle_and_page_associations(self):
        project, page = self.project(), self.page()
        project_path, link_path = f"/projects/{project}", f"/pages/{page}/project"
        original = self.call("GET", "/projects")[0]
        self.assertEqual(original["id"], project)
        self.call("PATCH", project_path, json={
            "name": "Renomeado", "description": "Descrição", "expected_updated_at": original["updated_at"],
        })
        self.call("PATCH", link_path, 404, json={"project_id": "ausente", "expected_revision": 1, "expected_generation": 1})
        linked = self.call("PATCH", link_path, json={"project_id": project, "expected_revision": 1, "expected_generation": 1})
        self.assertEqual((linked["project_id"], linked["revision"]), (project, 2))
        self.call("PATCH", link_path, 409, json={"project_id": None, "expected_revision": 1, "expected_generation": 1})
        self.call("POST", project_path + "/status", json={"status": "archived"})
        details = self.call("GET", project_path)
        self.assertEqual(details["project"]["name"], "Renomeado")
        self.assertEqual(details["project"]["status"], "archived")
        self.assertEqual([row["id"] for row in details["pages"]], [page])
        self.call("PATCH", link_path, json={"project_id": None, "expected_revision": 2, "expected_generation": 2})
        self.call("PATCH", link_path, 422, json={"project_id": project, "expected_revision": 3, "expected_generation": 3})
        self.call("POST", project_path + "/conversations/sample", 422)
        self.call("POST", project_path + "/status", json={"status": "active"})
        self.call("PATCH", link_path, json={"project_id": project, "expected_revision": 3, "expected_generation": 3})

    def test_concurrent_project_edits_reject_stale_form_and_preserve_winner(self):
        original = self.call("POST", "/projects", 201, json={"name": "Original", "description": "Descrição inicial"})
        path = f"/projects/{original['id']}"
        self.call("PATCH", path, 422, json={"name": "Sem versão"})
        changes = [("Nome alterado", original["description"]), (original["name"], "Descrição alterada")]
        responses = self.race(*[
            ("PATCH", path, {
                "name": name, "description": description, "expected_updated_at": original["updated_at"],
            })
            for name, description in changes
        ])
        self.assert_statuses(responses, 200, 409)
        winner = next(response.json() for response in responses if response.status_code == 200)
        self.assertEqual(self.call("GET", path)["project"], winner)
        updated = self.call("PATCH", path, json={
            "name": "Nome alterado", "description": "Descrição alterada", "expected_updated_at": winner["updated_at"],
        })
        self.assertEqual((updated["name"], updated["description"]), ("Nome alterado", "Descrição alterada"))

    def test_archive_races_with_page_and_conversation_associations(self):
        for association in ("page", "conversation"):
            with self.subTest(association=association):
                project, page = self.project(), self.page()
                endpoint = f"/projects/{project}"
                link = (("PATCH", f"/pages/{page}/project", {"project_id": project, "expected_revision": 1, "expected_generation": 1})
                        if association == "page" else ("POST", endpoint + "/conversations/sample", None))
                archived, linked = self.race(("POST", endpoint + "/status", {"status": "archived"}), link)
                self.assertEqual(archived.status_code, 200, archived.text)
                self.assertIn(linked.status_code, (200, 422), linked.text)
                details = self.call("GET", endpoint)
                self.assertEqual(details["project"]["status"], "archived")
                observed = details["pages"] if association == "page" else details["conversations"]
                self.assertEqual(bool(observed), linked.status_code == 200)

    def test_conversations_fts_branches_and_links_preserve_original(self):
        page, project = self.page(), self.project()
        page_link = f"/pages/{page}/conversations/sample"
        project_link = f"/projects/{project}/conversations/sample"
        for offset, identifier in ((0, "sample"), (1, "older")):
            listing = self.call("GET", "/conversations", params={"offset": offset, "limit": 1})
            self.assertEqual(listing["total"], 2)
            self.assertEqual([row["id"] for row in listing["items"]], [identifier])
        hits = self.call("GET", "/conversations/search", params={"q": "alternativo"})
        self.assertEqual([(row["id"], row["node_id"]) for row in hits], [("sample", "branch")])
        original = self.call("GET", "/conversations/sample")
        self.assertEqual([[node["node_id"] for node in path] for path in original["paths"]],
                         [["root", "first"], ["root", "branch"]])
        self.assertEqual(original["current_path"], 1)
        for path in (page_link, project_link):
            self.call("POST", path)
            self.call("POST", path, 409)
        self.assertEqual(self.call("GET", f"/pages/{page}/conversations")[0]["id"], "sample")
        self.assertEqual(self.call("GET", "/conversations/sample")["projects"][0]["id"], project)
        self.assertEqual(self.call("GET", f"/projects/{project}")["conversations"][0]["id"], "sample")
        self.call("POST", f"/projects/{project}/status", json={"status": "archived"})
        for path in (page_link, project_link):
            self.call("DELETE", path)
            self.call("DELETE", path, 404)
        self.assertEqual(self.call("GET", "/conversations/sample"), original)
        self.assertEqual(self.call("GET", f"/pages/{page}/conversations"), [])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT raw_json FROM conversations WHERE id='sample'").fetchone()[0],
                             '{"fixture":true}')
        for path in ("/conversations/ausente", "/projects/ausente", "/pages/ausente", "/workspaces/ausente/pages"):
            self.call("GET", path, 404)
        self.call("POST", f"/pages/{page}/conversations/ausente", 404)
        self.call("POST", f"/projects/{project}/conversations/ausente", 404)

    def test_workspace_tags_filter_intersection_excludes_trash_and_other_workspaces(self):
        other = self.call("POST", "/workspaces", 201, json={"name": "Outro"})["id"]
        here = f"/workspaces/{self.workspace}"
        parent = self.page("Contexto")
        child = self.page("Encontrada", parent=parent)
        singly = self.page("Uma tag")
        trashed = self.page("Lixeira", parent=parent)
        tag_a, tag_b = [self.call("POST", f"{here}/tags", 201, json={"name": name})
                        for name in ("Alfa", "Beta")]
        foreign = self.call("POST", f"/workspaces/{other}/tags", 201, json={"name": "Alfa"})
        self.assertEqual(self.call("GET", f"{here}/tags"), [tag_a, tag_b])
        for page, tags in ((child, (tag_a, tag_b)), (singly, (tag_a,)), (trashed, (tag_a, tag_b))):
            for tag in tags:
                self.call("POST", f"/pages/{page}/tags/{tag['id']}")
        self.call("POST", f"/pages/{trashed}/trash", json={"expected_revision": 1, "expected_generation": 1})
        results = self.call("GET", f"{here}/pages",
                            params=[("tag_id", tag_a["id"]), ("tag_id", tag_b["id"])])
        self.assertEqual([(node["id"], node["parent_id"]) for node in results], [(child, parent)])
        self.assertEqual(self.call("GET", f"{here}/pages", params={"tag_id": foreign["id"]}), [])
        self.assertEqual({node["id"] for node in self.call("GET", f"{here}/pages")}, {parent, child, singly})
        self.call("GET", "/workspaces/ausente/tags", 404)

    def test_conversation_catalog_deduplicates_and_excludes_before_pagination(self):
        path = "/conversations"
        page, project = self.page(), self.project()
        self.call("GET", path, 422, params={"q": '"', "mode": "content"})
        title = self.call("GET", path, params={"q": " SINTET ", "mode": "title", "contract": "catalog-v1"})
        self.assertEqual(title["contract"], "catalog-v1")
        self.assertEqual(self.call("GET", path, params={"q": "   ", "mode": "content"})["total"], 2)
        self.assertEqual([item["id"] for item in title["items"]], ["sample"])

        # A mesma consulta encontra duas mensagens da mesma conversa.
        result = self.call("GET", path, params={"q": "resposta OR alternativo", "mode": "content", "limit": 1})
        self.assertEqual((result["total"], [row["id"] for row in result["items"]]), (1, ["sample"]))
        for offset in (0, 1):
            hits = self.call("GET", path + "/search", params={
                "q": "resposta OR alternativo", "paginated": "true", "limit": 1, "offset": offset,
            })
            self.assertEqual(hits["total"], 2)
            self.assertEqual(len(hits["items"]), 1)
            if offset == 0:
                first = hits["items"][0]["node_id"]
            else:
                self.assertNotEqual(hits["items"][0]["node_id"], first)

        self.call("POST", f"/pages/{page}/conversations/sample")
        self.call("POST", f"/projects/{project}/conversations/sample")
        for exclusion, identifier in (("exclude_page_id", page), ("exclude_project_id", project)):
            result = self.call("GET", path, params={exclusion: identifier, "limit": 1})
            self.assertEqual((result["total"], [row["id"] for row in result["items"]]), (1, ["older"]))
            self.assertEqual(self.call("GET", path, params={
                exclusion: identifier, "q": "alternativo", "mode": "content",
            }), {"total": 0, "items": []})

    def test_validation_body_limits_headers_and_read_origin(self):
        marker = "Marcador privado sintético"
        invalid = self.call("POST", "/workspaces", 422, json={"name": {"detail": marker}})
        self.assertNotIn(marker, str(invalid))
        self.call("POST", "/workspaces", 422, content=b'{"name":',
                  headers={"Content-Type": "application/json"})
        self.call("GET", "/conversations", 422, params={"offset": 2**63})
        self.call("GET", "/workspaces", 403, headers={"Origin": "http://origem.invalid"})
        self.call("GET", "/workspaces", 403, headers={"X-Forwarded-For": "127.0.0.1"})
        self.call("POST", "/workspaces", 400, content=b"{}", headers={"Content-Length": "1"})
        self.call("POST", "/auth/login", 413, content=b"x" * (LOGIN_BODY_LIMIT + 1))
        self.call("GET", "/workspaces/", 404, headers={"Host": "origem.invalid"})

        content = "linha sintética✨\n" * 16_000
        self.assertGreater(len(content.encode()), DEFAULT_BODY_LIMIT)
        page = self.page(content=content)
        self.assertEqual(self.call("GET", f"/pages/{page}")["content"], content)

        def chunks():
            yield b"x" * DEFAULT_BODY_LIMIT
            yield b"x"

        self.call("POST", "/workspaces", 413, content=chunks())
        response = self.client.options("/api/v1/workspaces", headers={"Access-Control-Request-Method": "POST"})
        self.assertNotIn("access-control-allow-origin", response.headers)
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(response.headers["x-frame-options"], "DENY")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_https_accepts_forwarded_scheme_only_from_configured_proxy(self):
        host = "knowledge.example.test"
        proxy = "192.0.2.10"
        forwarded = ProxyHeadersMiddleware(app, trusted_hosts=proxy)
        with patch.dict(os.environ, {
            "VILLAZ_ENV": "stg", "VILLAZ_AUTH_ORIGIN": f"https://{host}",
            "VILLAZ_AUTH_ALLOW_HTTP": "0",
        }):
            for peer, expected in ((proxy, 200), ("192.0.2.11", 403)):
                with self.subTest(peer=peer), TestClient(
                    forwarded, base_url=f"http://{host}", client=(peer, 12345),
                ) as client:
                    response = client.get("/api/v1/health", headers={
                        "X-Forwarded-Proto": "https", "X-Forwarded-For": "198.51.100.5",
                    })
                    self.assertEqual(response.status_code, expected)

    def test_production_library_and_writes_require_session_csrf_and_authorized_database(self):
        origin = "https://knowledge.example.test"
        env = {
            "VILLAZ_ENV": "prd", "VILLAZ_AUTH_ORIGIN": origin,
            "VILLAZ_AUTH_ALLOW_HTTP": "0", "VILLAZ_PRD_DATABASE": str(self.path),
        }
        with patch.dict(os.environ, env), patch.object(write, "DEV_ROOT", self.path.parent / "dev"):
            with TestClient(app, base_url=origin, headers={"Origin": origin}) as client:
                self.assertEqual(client.get("/api/v1/conversations").status_code, 401)
                login = client.post("/api/v1/auth/login", json={"password": PASSWORD})
                self.assertEqual(login.status_code, 200, login.text)
                self.assertIn("__Host-villaz_session=", login.headers["set-cookie"])
                self.assertEqual(client.get("/api/v1/conversations/sample").status_code, 200)
                self.assertEqual(client.get("/api/v1/projects").status_code, 200)
                self.assertEqual(client.post("/api/v1/workspaces", json={"name": "Sintético"}).status_code, 403)
                client.headers["X-VillaZ-CSRF"] = login.json()["csrf_token"]

                for wrong in ("", str(self.path.with_name("auth.sqlite3"))):
                    with self.subTest(authorized=wrong), patch.dict(os.environ, {"VILLAZ_PRD_DATABASE": wrong}):
                        self.assertEqual(client.get("/api/v1/projects").status_code, 403)
                        self.assertEqual(client.post("/api/v1/workspaces", json={"name": "Bloqueado"}).status_code, 403)

                with patch.object(write, "DEV_ROOT", self.path.parent):
                    self.assertEqual(client.post("/api/v1/workspaces", json={"name": "Bloqueado"}).status_code, 403)

                response = client.post("/api/v1/workspaces", json={"name": "Sintético PRD"})
                self.assertEqual(response.status_code, 201, response.text)
                self.assertIn(response.json(), client.get("/api/v1/workspaces").json())

                with patch.dict(os.environ, {"VILLAZ_ENV": "stg"}):
                    self.assertEqual(client.get("/api/v1/conversations").status_code, 403)
                    self.assertEqual(client.post("/api/v1/workspaces", json={"name": "Bloqueado"}).status_code, 403)

    def test_incompatible_or_missing_core_is_never_created_or_migrated(self):
        missing = self.path.with_name("missing.sqlite3")
        with patch.dict(os.environ, {"VILLAZ_DATABASE": str(missing)}):
            self.call("GET", "/workspaces", 503)
            self.call("POST", "/workspaces", 503, json={"name": "Sintético"})
        self.assertFalse(missing.exists())
        incompatible = self.path.with_name("legacy.sqlite3")
        with closing(sqlite3.connect(incompatible)) as db:
            db.execute("PRAGMA user_version=3")
        with patch.dict(os.environ, {"VILLAZ_DATABASE": str(incompatible)}):
            self.call("GET", "/workspaces", 503)
            self.call("POST", "/workspaces", 503, json={"name": "Sintético"})
        with closing(sqlite3.connect(incompatible)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT name FROM sqlite_schema").fetchall(), [])

    def test_busy_response_and_domain_authorizer(self):
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            response = self.client.post("/api/v1/workspaces", json={"name": "Ocupado"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers["retry-after"], "1")
            self.assertNotIn("locked", response.text)
        self.call("POST", "/workspaces", 201, json={"name": "Ocupado"})
        with closing(open_domain_database(self.path)) as db:
            for statement in (
                "UPDATE conversations SET title='Alterada'",
                "DELETE FROM message_nodes",
                "INSERT INTO pages_search(pages_search) VALUES ('delete-all')",
                "CREATE TEMP TABLE shadow (id TEXT)",
                "PRAGMA foreign_keys=OFF",
                "PRAGMA defer_foreign_keys=ON",
                "ATTACH ':memory:' AS external",
            ):
                with self.subTest(statement=statement), self.assertRaises(sqlite3.DatabaseError):
                    db.execute(statement)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            db.execute("BEGIN IMMEDIATE")
            db.execute("PRAGMA defer_foreign_keys=ON")
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("PRAGMA defer_foreign_keys=OFF")
            db.execute("INSERT INTO tags VALUES ('tag', 'ausente', 'Nome', 'nome')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.commit()
            db.rollback()
            self.assertEqual(db.execute("SELECT count(*) FROM tags").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
