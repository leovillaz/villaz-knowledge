"""Migracao representativa do acervo legado para v6."""

import json
import sqlite3
import unittest

from contextlib import closing

import test_migrate_v6 as base

from villaz_knowledge import (
    auth_sessions as auth,
    core,
    knowledge,
    schema_integrity,
    schema_versions as sv,
    workspace_scope as scope,
    workspace_search as search,
)

from villaz_knowledge.identity_candidate import (
    candidate_database,
)

from villaz_knowledge.content_database import (
    content_database,
)


NEEDLE = "cp05sharedneedle"


class RepresentativeMigrationTests(unittest.TestCase):

    migrate = base.MigrationV6Tests.migrate
    source_hashes = base.MigrationV6Tests.source_hashes

    def setUp(self):
        base.MigrationV6Tests.setUp(self)

        with closing(
            sqlite3.connect(self.knowledge)
        ) as db:

            db.execute("PRAGMA foreign_keys=ON")

            self.workspace_b = core.create_workspace(
                db, "Synthetic Workspace B"
            )

            self.project_a = knowledge.create_project(
                db, "Synthetic Project A"
            )["id"]

            self.project_b = knowledge.create_project(
                db, "Synthetic Historical Project"
            )["id"]

            self.project_free = knowledge.create_project(
                db, "Synthetic Unlinked Project"
            )["id"]

            self.child = core.create_page(
                db,
                self.workspace,
                "Synthetic Child A",
                NEEDLE + " page A",
                parent=self.page,
                project_id=self.project_a,
            )["document_id"]

            history = core.create_page(
                db,
                self.workspace_b,
                "Synthetic Historical Page",
                "Original historical content",
                project_id=self.project_b,
            )

            self.history = history["document_id"]

            knowledge.update_document(
                db,
                self.history,
                history["revision"],
                title="Synthetic Historical Page",
                content=NEEDLE + " page B",
                project_id=None,
                expected_generation=history["generation"],
            )

            discarded = core.create_page(
                db,
                self.workspace_b,
                "Synthetic Discarded Page",
                NEEDLE + " discarded",
            )

            self.discarded = discarded["document_id"]

            knowledge.set_document_status(
                db,
                self.discarded,
                discarded["revision"],
                "trashed",
                expected_generation=discarded["generation"],
            )

            self.tag = core.create_tag(
                db, self.workspace, "Synthetic Tag"
            )

            core.link_tag(
                db, self.child, self.tag
            )

            core.link_reference(
                db, self.page, self.child
            )

            for identifier in (
                "conversation-a",
                "conversation-b",
                "conversation-free",
            ):
                self.insert_conversation(
                    db, identifier
                )

            db.commit()

            core.link_conversation(
                db, self.child, "conversation-a"
            )

            knowledge.link_conversation_project(
                db, "conversation-a", self.project_a
            )

            knowledge.link_conversation_project(
                db, "conversation-b", self.project_b
            )

            db.commit()

    def insert_conversation(self, db, identifier):

        raw = json.dumps(
            {
                "id": identifier,
                "title": identifier,
                "synthetic": True,
            },
            ensure_ascii=False,
        )

        db.execute("""
            INSERT INTO conversations (
                id, title, created_at,
                updated_at, current_node_id, raw_json
            )
            VALUES (?, ?, 1000, 2000, 'node-2', ?)
        """, (identifier, identifier, raw))

        db.executemany("""
            INSERT INTO message_nodes (
                conversation_id,
                node_id,
                parent_node_id,
                child_order,
                role,
                content_type,
                text_content
            )
            VALUES (?, ?, ?, ?, ?, 'text', ?)
        """, (
            (
                identifier, "node-1", None,
                0, "user", NEEDLE + " question",
            ),
            (
                identifier, "node-2", "node-1",
                0, "assistant", NEEDLE + " response",
            ),
        ))

    def open_final(self):
        return candidate_database(
            self.destination,
            version=sv.FINAL_VERSION,
        )

    def test_preserves_representative_content(self):

        tables = (
            "documents",
            "document_revisions",
            "document_generations",
            "pages",
            "tags",
            "page_tags",
            "page_references",
            "page_conversations",
            "conversation_projects",
            "message_nodes",
        )

        before_hashes = self.source_hashes()

        with closing(
            sqlite3.connect(self.knowledge)
        ) as legacy:

            before = {
                table: legacy.execute(
                    f"SELECT * FROM {table} ORDER BY 1, 2"
                ).fetchall()
                for table in tables
            }

            raw_before = legacy.execute("""
                SELECT id, raw_json
                FROM conversations ORDER BY id
            """).fetchall()

        report = self.migrate()

        self.assertEqual(
            report["conversations"], 3
        )

        self.assertEqual(
            report["message_nodes"], 6
        )

        self.assertEqual(
            self.source_hashes(),
            before_hashes,
        )

        with self.open_final() as db:

            for table, records in before.items():
                with self.subTest(table=table):
                    fields = {"page_conversations": "page_id, conversation_id, created_at",
                              "conversation_projects": "project_id, conversation_id, created_at"}.get(table, "*")
                    self.assertEqual(
                        db.execute(
                            f"SELECT {fields} FROM {table} "
                            "ORDER BY 1, 2"
                        ).fetchall(),
                        records,
                    )

            self.assertEqual(
                db.execute("""
                    SELECT id, raw_json
                    FROM conversations ORDER BY id
                """).fetchall(),
                raw_before,
            )

            schema_integrity.validate_integrity(
                db, final_only=True
            )

    def test_assigns_workspace_from_history_and_links(self):

        self.migrate()

        with self.open_final() as db:

            projects = dict(db.execute("""
                SELECT id, workspace_id
                FROM projects
            """))

            conversations = dict(db.execute("""
                SELECT id, workspace_id
                FROM conversations
            """))

            self.assertEqual(
                projects[self.project_a],
                self.workspace,
            )

            self.assertEqual(
                projects[self.project_b],
                self.workspace_b,
            )

            self.assertEqual(
                projects[self.project_free],
                self.workspace,
            )

            self.assertEqual(
                conversations["conversation-a"],
                self.workspace,
            )

            self.assertEqual(
                conversations["conversation-b"],
                self.workspace_b,
            )

            self.assertEqual(
                conversations["conversation-free"],
                self.workspace,
            )

            self.assertIsNone(db.execute("""
                SELECT project_id
                FROM documents WHERE id=?
            """, (self.history,)).fetchone()[0])

            self.assertEqual(db.execute("""
                SELECT project_id
                FROM document_revisions
                WHERE document_id=? AND revision=1
            """, (self.history,)).fetchone()[0],
                self.project_b,
            )

    def test_preserves_scoped_search(self):

        self.migrate()

        with self.open_final() as db:

            login = auth.login(
                db,
                "legacy-admin",
                base.PASSWORD,
                origin="127.0.0.1",
            )

        with content_database(
            self.destination, writable=False
        ) as db:

            db.execute("BEGIN")

            try:
                pages_a = search.search_pages(
                    db,
                    login.token,
                    self.workspace,
                    NEEDLE,
                )

                pages_b = search.search_pages(
                    db,
                    login.token,
                    self.workspace_b,
                    NEEDLE,
                )

                messages_a = search.search_messages(
                    db,
                    login.token,
                    self.workspace,
                    NEEDLE,
                )

                messages_b = search.search_messages(
                    db,
                    login.token,
                    self.workspace_b,
                    NEEDLE,
                )

                self.assertEqual(
                    {item["id"] for item in pages_a["items"]},
                    {self.child},
                )

                self.assertEqual(
                    {item["id"] for item in pages_b["items"]},
                    {self.history},
                )

                self.assertEqual(
                    messages_a["total"], 4
                )

                self.assertEqual(
                    messages_b["total"], 2
                )

                self.assertEqual(
                    {item["id"] for item in messages_b["items"]},
                    {"conversation-b"},
                )

            finally:
                db.rollback()

    def test_rejects_ambiguous_legacy_scope(self):

        with closing(
            sqlite3.connect(self.knowledge)
        ) as db:

            db.execute("PRAGMA foreign_keys=ON")

            knowledge.link_conversation_project(
                db,
                "conversation-a",
                self.project_b,
            )

            db.commit()

        before = self.source_hashes()

        with self.assertRaises(scope.ScopeConflict):
            self.migrate()

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            self.source_hashes(), before
        )

        self.assertEqual(
            list(self.root.glob(".migration-v6-*")),
            [],
        )

    def test_final_rejects_cross_workspace_relations(self):

        self.migrate()

        with self.open_final() as db:

            with self.assertRaises(sqlite3.IntegrityError):
                with db:
                    db.execute("""
                        INSERT INTO page_conversations (
                            page_id,
                            conversation_id,
                            created_at
                        )
                        VALUES (?, ?, ?)
                    """, (
                        self.history,
                        "conversation-a",
                        "synthetic",
                    ))

            with self.assertRaises(sqlite3.IntegrityError):
                with db:
                    db.execute("""
                        INSERT INTO conversation_projects (
                            project_id,
                            conversation_id,
                            created_at
                        )
                        VALUES (?, ?, ?)
                    """, (
                        self.project_b,
                        "conversation-a",
                        "synthetic",
                    ))

            schema_integrity.validate_integrity(
                db, final_only=True
            )
