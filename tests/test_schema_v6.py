import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge import (
    authorization as acl,
    workspace_scope as scope,
    lifecycle,
    core,
    schema_v6,
    schema_versions as sv,
    schema_integrity,
)

from villaz_knowledge.identity_candidate import (
    build_candidate,
    candidate_database,
)


class FinalSchemaTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(
            prefix="villaz-v6-test-"
        )

        self.addCleanup(temporary.cleanup)

        self.path = (
            Path(temporary.name) / "fixture.sqlite3"
        )

        owner = build_candidate(
            self.path,
            username="synthetic-admin",
            display_name="Synthetic Administrator",
            password="Synthetic-CP05-Password-2026",
        )

        with candidate_database(self.path) as db:

            fallback = db.execute("""
                SELECT id FROM workspaces
                ORDER BY id LIMIT 1
            """).fetchone()

            self.workspace = (
                fallback[0] if fallback
                else core.create_workspace(
                    db, "Synthetic Workspace"
                )
            )

            db.execute("BEGIN IMMEDIATE")

            with db:
                acl.install_workspace_acl(
                    db, legacy_owner_id=owner
                )

            scope.install_workspace_scope(
                db,
                legacy_owner_id=owner,
                fallback_workspace_id=self.workspace,
            )

        lifecycle.migrate_candidate(self.path)

        with candidate_database(
            self.path, version=6005
        ) as db:

            with db:
                db.execute("""
                    INSERT INTO projects (
                        id, name, created_at,
                        updated_at, status, workspace_id
                    )
                    VALUES (
                        'project-1', 'Synthetic Project',
                        '2026-12-05', '2026-12-05',
                        'active', ?
                    )
                """, (self.workspace,))

                db.execute("""
                    INSERT INTO conversations (
                        id, title, workspace_id,
                        source, external_id, raw_json
                    )
                    VALUES (
                        'conversation-1',
                        'Synthetic Conversation',
                        ?, 'chatgpt', 'external-1', '{}'
                    )
                """, (self.workspace,))

                db.execute("""
                    INSERT INTO conversation_projects (
                        project_id, conversation_id,
                        created_at
                    )
                    VALUES (
                        'project-1', 'conversation-1',
                        '2026-12-05'
                    )
                """)

    def open_raw(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys=ON")
        db.create_function(
            "villaz_purge_target", 1,
            lambda identifier: 0
        )
        return db

    def test_promote_candidate(self):
        with closing(self.open_raw()) as db:
            identity = schema_v6.promote_candidate(db)

            self.assertEqual(
                identity.version, sv.FINAL_VERSION
            )

            self.assertEqual(
                identity.application_id,
                sv.FINAL_APPLICATION_ID
            )

    def test_preserves_data_and_links(self):
        with closing(self.open_raw()) as db:

            tables = (
                "projects", "conversations",
                "conversation_projects",
                "principals", "credentials",
                "workspaces",
            )

            before = {
                table: db.execute(
                    f"SELECT * FROM {table}"
                ).fetchall()
                for table in tables
            }

            schema_v6.promote_candidate(db)

            for table in tables:
                fields = ("project_id, conversation_id, created_at"
                          if table == "conversation_projects" else "*")
                self.assertEqual(
                    db.execute(
                        f"SELECT {fields} FROM {table}"
                    ).fetchall(),
                    before[table],
                )

    def test_required_columns(self):
        with closing(self.open_raw()) as db:
            schema_v6.promote_candidate(db)

            for table, columns in (
                ("projects", ("workspace_id",)),
                (
                    "conversations",
                    (
                        "id", "workspace_id",
                        "source", "external_id"
                    ),
                ),
            ):
                info = {
                    row[1]: row[3]
                    for row in db.execute(
                        f"PRAGMA table_info({table})"
                    )
                }

                for column in columns:
                    self.assertEqual(
                        info[column], 1,
                        f"{table}.{column}",
                    )

    def test_preserves_indexes_and_triggers(self):
        with closing(self.open_raw()) as db:

            query = """
                SELECT type, name
                FROM sqlite_master
                WHERE type IN ('trigger', 'index')
                  AND sql IS NOT NULL
                ORDER BY type, name
            """

            before = db.execute(query).fetchall()

            schema_v6.promote_candidate(db)

            self.assertEqual(
                before,
                db.execute(query).fetchall()
            )

    def test_rollback_after_rebuild(self):
        with closing(self.open_raw()) as db:

            original = schema_v6._rebuild

            def fail_after_rebuild(connection, table):
                original(connection, table)

                if table == "projects":
                    raise RuntimeError(
                        "synthetic_failure"
                    )

            with patch.object(
                schema_v6,
                "_rebuild",
                side_effect=fail_after_rebuild,
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "synthetic_failure",
                ):
                    schema_v6.promote_candidate(db)

            self.assertEqual(
                sv.read_identity(db).version,
                6005
            )

            self.assertEqual(
                db.execute(
                    "PRAGMA foreign_keys"
                ).fetchone()[0],
                1
            )

            schema_integrity.validate_integrity(db)

            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM projects"
                ).fetchone()[0],
                1
            )

    def test_rejects_second_promotion(self):
        with closing(self.open_raw()) as db:
            schema_v6.promote_candidate(db)

            with self.assertRaises(RuntimeError):
                schema_v6.promote_candidate(db)

    def test_candidate_connection_rejects_v6(self):
        with closing(self.open_raw()) as db:
            schema_v6.promote_candidate(db)

        with self.assertRaises(RuntimeError):
            with candidate_database(
                self.path, version=6005
            ):
                pass
