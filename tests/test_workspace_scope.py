import sqlite3
import tempfile
import unittest

from pathlib import Path
from uuid import uuid4

from villaz_knowledge import (
    auth_sessions as auth,
    authorization as acl,
    core,
    knowledge,
    workspace_scope as scope,
)

from villaz_knowledge.identity import create_user
from villaz_knowledge.identity_candidate import (
    build_candidate,
    candidate_database,
)


PASSWORD = "synthetic-scope-test-password"
ORIGIN = "127.0.0.1"


class WorkspaceScopeTests(unittest.TestCase):

    def setUp(self):
        root = Path(
            self.enterContext(
                tempfile.TemporaryDirectory()
            )
        )

        self.path = root / "scope.sqlite3"

        self.owner = build_candidate(
            self.path,
            username="owner",
            display_name="Owner",
            password=PASSWORD,
        )

        self.db = self.enterContext(
            candidate_database(self.path)
        )

        self.first = self.db.execute(
            "SELECT id FROM workspaces"
        ).fetchone()[0]

        self.second = core.create_workspace(
            self.db, "Secundário"
        )

        self.project = knowledge.create_project(
            self.db, "Projeto legado"
        )["id"]

        self.page = core.create_page(
            self.db, self.first,
            "Página original",
            "Conteúdo original",
            project_id=self.project,
        )["document_id"]

        with auth._transaction(self.db):
            self.other = create_user(
                self.db,
                username="other",
                display_name="Other",
                password=PASSWORD,
                must_change_password=False,
            )

            self.db.execute("""
                INSERT INTO conversations
                (id, title, raw_json)
                VALUES ('legacy-chat', 'Conversa', '{}')
            """)

            self.db.execute("""
                INSERT INTO conversation_projects
                VALUES (?, 'legacy-chat', '2026-01-01')
            """, (self.project,))

            acl.install_workspace_acl(
                self.db,
                legacy_owner_id=self.owner,
            )

    def migrate(self):
        return scope.install_workspace_scope(
            self.db,
            legacy_owner_id=self.owner,
            fallback_workspace_id=self.second,
        )

    def login(self, username="owner"):
        return auth.login(
            self.db, username, PASSWORD,
            origin=ORIGIN,
        ).token

    def insert_conversation(
        self, workspace, external="legacy-chat",
    ):
        identifier = str(uuid4())

        with auth._transaction(self.db):
            self.db.execute("""
                INSERT INTO conversations (
                    id, title, raw_json,
                    workspace_id, source, external_id
                )
                VALUES (?, 'Sintética', '{}',
                        ?, 'chatgpt', ?)
            """, (
                identifier, workspace, external,
            ))

        return identifier

    def test_migration_preserves_data(self):
        result = self.migrate()

        self.assertEqual(
            result,
            {"projects": 1, "conversations": 1},
        )

        self.assertEqual(
            core.get_page(
                self.db, self.page
            )["content"],
            "Conteúdo original",
        )

        for table in ("projects", "conversations"):
            self.assertEqual(
                self.db.execute(
                    f"SELECT workspace_id FROM {table}"
                ).fetchone()[0],
                self.first,
            )

        scope.validate_scope(self.db)

    def test_unlinked_resources_use_explicit_fallback(self):
        identifier = knowledge.create_project(
            self.db, "Projeto sem vínculos"
        )["id"]

        self.migrate()

        self.assertEqual(
            knowledge.get_project(
                self.db, identifier
            )["workspace_id"],
            self.second,
        )

    def test_historical_project_links_are_preserved(self):
        original = core.get_page(
            self.db, self.page
        )

        knowledge.update_document(
            self.db,
            self.page,
            original["revision"],
            title=original["title"],
            content=original["content"],
            project_id=None,
            expected_generation=original["generation"],
        )

        self.migrate()

        self.assertEqual(
            knowledge.get_project(
                self.db, self.project
            )["workspace_id"],
            self.first,
        )

    def test_conflicting_mapping_rolls_back(self):
        core.create_page(
            self.db,
            self.second,
            "Vínculo incompatível",
            project_id=self.project,
        )

        with self.assertRaises(scope.ScopeConflict):
            self.migrate()

        self.assertEqual(
            self.db.execute(
                "PRAGMA user_version"
            ).fetchone()[0],
            6003,
        )

        self.assertEqual(
            self.db.execute(
                "PRAGMA foreign_keys"
            ).fetchone()[0],
            1,
        )

        columns = {
            row[1] for row in self.db.execute(
                "PRAGMA table_info(projects)"
            )
        }

        self.assertNotIn("workspace_id", columns)

    def test_workspace_names_scoped_to_owner(self):
        self.migrate()

        identifier = scope.create_workspace(
            self.db, self.login("other"), "Principal"
        )

        self.assertNotEqual(identifier, self.first)

        with self.assertRaises(sqlite3.IntegrityError):
            scope.create_workspace(
                self.db,
                self.login("other"),
                "PRINCIPAL",
            )

    def test_conversation_dedup_per_workspace(self):
        self.migrate()

        self.insert_conversation(self.second)

        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_conversation(self.first)

    def test_cross_workspace_conversation_project(self):
        self.migrate()

        identifier = self.insert_conversation(
            self.second
        )

        with self.assertRaises(sqlite3.IntegrityError):
            with auth._transaction(self.db):
                self.db.execute("""
                    INSERT INTO conversation_projects
                    VALUES (?, ?, '2026-01-01')
                """, (
                    self.project, identifier,
                ))

    def test_cross_workspace_page_conversation(self):
        self.migrate()

        identifier = self.insert_conversation(
            self.second
        )

        with self.assertRaises(sqlite3.IntegrityError):
            with auth._transaction(self.db):
                self.db.execute("""
                    INSERT INTO page_conversations
                    VALUES (?, ?, '2026-01-01')
                """, (
                    self.page, identifier,
                ))

    def test_cross_workspace_document_project(self):
        self.migrate()

        token = self.login()

        project = scope.create_project(
            self.db, token,
            self.second, "Outro projeto",
        )["id"]

        with self.assertRaises(sqlite3.IntegrityError):
            with auth._transaction(self.db):
                self.db.execute("""
                    UPDATE documents SET project_id=?
                    WHERE id=?
                """, (project, self.page))

    def test_scope_is_immutable(self):
        self.migrate()

        with self.assertRaises(sqlite3.IntegrityError):
            with auth._transaction(self.db):
                self.db.execute("""
                    UPDATE projects SET workspace_id=?
                    WHERE id=?
                """, (
                    self.second, self.project,
                ))

    def test_creation_in_authorized_workspace(self):
        self.migrate()

        token = self.login("other")

        workspace = scope.create_workspace(
            self.db, token, "Privado"
        )

        project = scope.create_project(
            self.db, token,
            workspace, "Projeto privado",
        )

        page = scope.create_page(
            self.db, token,
            workspace,
            "Página privada",
            "Conteúdo privado",
            project_id=project["id"],
        )

        self.assertEqual(
            page["workspace_id"], workspace
        )

        self.assertEqual(page["generation"], 1)

        self.assertEqual(
            self.db.execute("""
                SELECT workspace_id FROM pages_search
                WHERE document_id=?
            """, (
                page["document_id"],
            )).fetchone()[0],
            workspace,
        )

        scope.validate_scope(self.db)

    def test_private_workspace_creation_denied(self):
        self.migrate()

        token = self.login("other")

        with self.assertRaises(acl.ResourceNotFound):
            scope.create_page(
                self.db, token,
                self.first, "Não autorizado"
            )

    def test_foreign_project_is_hidden(self):
        self.migrate()

        token = self.login("other")

        workspace = scope.create_workspace(
            self.db, token, "Privado"
        )

        with self.assertRaises(acl.ResourceNotFound):
            scope.create_page(
                self.db, token, workspace,
                "Página", project_id=self.project,
            )

    def test_historical_project_blocks_transfer(self):
        original = core.get_page(
            self.db, self.page
        )

        knowledge.update_document(
            self.db,
            self.page,
            original["revision"],
            title=original["title"],
            content=original["content"],
            project_id=None,
            expected_generation=original["generation"],
        )

        self.migrate()

        with self.assertRaises(sqlite3.IntegrityError):
            with auth._transaction(self.db):
                self.db.execute("""
                    UPDATE pages SET workspace_id=?
                    WHERE document_id=?
                """, (self.second, self.page))

    def test_integrity_and_acl_after_rebuild(self):
        self.migrate()

        token = self.login()

        acl.set_member(
            self.db, token,
            self.first, self.other, "viewer",
            expected_acl_version=1,
        )

        self.assertEqual(
            self.db.execute("""
                SELECT acl_version FROM workspaces
                WHERE id=?
            """, (self.first,)).fetchone()[0],
            2,
        )

        scope.validate_scope(self.db)

        self.assertEqual(
            self.db.execute(
                "PRAGMA integrity_check"
            ).fetchall(),
            [("ok",)],
        )

        self.assertEqual(
            self.db.execute(
                "PRAGMA user_version"
            ).fetchone()[0],
            6004,
        )


if __name__ == "__main__":
    unittest.main()
