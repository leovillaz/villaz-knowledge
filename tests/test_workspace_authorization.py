import sqlite3
import tempfile
import unittest

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge import authorization as acl

from villaz_knowledge.identity import create_user

from villaz_knowledge.identity_candidate import (
    build_candidate,
    candidate_database,
)


PASSWORD = "synthetic-acl-test-password"
ORIGIN = "127.0.0.1"


class WorkspaceAuthorizationTests(unittest.TestCase):

    def setUp(self):
        root = Path(
            self.enterContext(
                tempfile.TemporaryDirectory()
            )
        )

        self.path = root / "acl.sqlite3"

        self.admin = build_candidate(
            self.path,
            username="admin",
            display_name="Admin",
            password=PASSWORD,
        )

        self.db = self.enterContext(
            candidate_database(self.path)
        )

        with self.transaction():

            self.owner = self.create_user("owner")
            self.editor = self.create_user("editor")
            self.viewer = self.create_user("viewer")

            self.workspace = self.db.execute(
                "SELECT id FROM workspaces"
            ).fetchone()[0]

            acl.install_workspace_acl(
                self.db,
                legacy_owner_id=self.owner,
            )

        self.owner_token = self.login("owner")
        self.editor_token = self.login("editor")
        self.viewer_token = self.login("viewer")
        self.admin_token = self.login("admin")

    @contextmanager
    def transaction(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def create_user(self, username):
        return create_user(
            self.db,
            username=username,
            display_name=username,
            password=PASSWORD,
            must_change_password=False,
        )

    def login(self, username):
        return auth.login(
            self.db, username, PASSWORD,
            origin=ORIGIN,
        ).token

    def access(self, token, action):
        with self.transaction():
            return acl.require_access(
                self.db,
                token,
                self.workspace,
                action,
            )

    def version(self):
        return self.db.execute(
            """
            SELECT acl_version
            FROM workspaces
            WHERE id=?
            """,
            (self.workspace,),
        ).fetchone()[0]

    def grant(self, principal, role, expected=None):
        return acl.set_member(
            self.db,
            self.owner_token,
            self.workspace,
            principal,
            role,
            expected_acl_version=(
                self.version()
                if expected is None
                else expected
            ),
        )

    def test_candidate_version(self):
        self.assertEqual(
            self.db.execute(
                "PRAGMA user_version"
            ).fetchone()[0],
            6003,
        )

    def test_owner_permissions(self):
        for action in acl.Action:
            with self.subTest(action=action):
                result = self.access(
                    self.owner_token, action
                )
                self.assertEqual(
                    result.role,
                    acl.WorkspaceRole.OWNER,
                )

    def test_private_workspace_is_hidden(self):
        for token in (
            self.editor_token,
            self.viewer_token,
            self.admin_token,
        ):
            with self.assertRaises(
                acl.ResourceNotFound
            ):
                self.access(
                    token, acl.Action.READ
                )

    def test_admin_has_no_implicit_content_access(self):
        with self.transaction():
            self.assertEqual(
                acl.list_accessible_workspaces(
                    self.db, self.admin_token
                ),
                [],
            )

    def test_editor_permissions(self):
        self.grant(self.editor, "editor")

        self.access(
            self.editor_token,
            acl.Action.EDIT_PAGE,
        )

        self.access(
            self.editor_token,
            acl.Action.READ_TRASH,
        )

        for action in (
            acl.Action.MANAGE_MEMBERS,
            acl.Action.TRANSFER_OWNERSHIP,
            acl.Action.RESTORE_REVISION,
            acl.Action.DELETE_EMPTY_WORKSPACE,
        ):
            with self.assertRaises(
                acl.PermissionDenied
            ):
                self.access(
                    self.editor_token, action
                )

    def test_viewer_read_only(self):
        self.grant(self.viewer, "viewer")

        for action in acl.Action:
            if action in acl.VIEWER_ACTIONS:
                self.access(
                    self.viewer_token, action
                )
            else:
                with self.assertRaises(
                    acl.PermissionDenied
                ):
                    self.access(
                        self.viewer_token, action
                    )

    def test_unknown_action_is_denied(self):
        with self.assertRaises(
            acl.PermissionDenied
        ):
            self.access(
                self.owner_token,
                "unknown_action",
            )

    def test_list_respects_memberships(self):
        self.grant(self.viewer, "viewer")

        with self.transaction():

            rows = (
                acl.list_accessible_workspaces(
                    self.db,
                    self.viewer_token,
                )
            )

            self.assertEqual(len(rows), 1)

            self.assertEqual(
                rows[0]["id"],
                self.workspace,
            )

            self.assertEqual(
                rows[0]["role"],
                "viewer",
            )

    def test_acl_version_changes(self):
        previous = self.version()

        self.grant(self.editor, "editor")

        self.assertGreater(
            self.version(), previous
        )

        previous = self.version()

        self.grant(self.editor, "viewer")

        self.assertGreater(
            self.version(), previous
        )

    def test_stale_acl_is_rejected(self):
        previous = self.version()

        self.grant(self.editor, "editor")

        with self.assertRaises(
            acl.ACLConflict
        ):
            self.grant(
                self.viewer,
                "viewer",
                expected=previous,
            )

        with self.assertRaises(
            acl.ResourceNotFound
        ):
            self.access(
                self.viewer_token,
                acl.Action.READ,
            )

    def test_membership_revocation(self):
        self.grant(self.editor, "editor")

        acl.remove_member(
            self.db,
            self.owner_token,
            self.workspace,
            self.editor,
            expected_acl_version=self.version(),
        )

        with self.assertRaises(
            acl.ResourceNotFound
        ):
            self.access(
                self.editor_token,
                acl.Action.READ,
            )

        # A conta continua ativa.
        with self.transaction():
            context = auth.require_session(
                self.db,
                self.editor_token,
            )

            self.assertEqual(
                context.principal_id,
                self.editor,
            )

    def test_disabled_member_is_denied(self):
        self.grant(self.editor, "editor")

        with self.transaction():
            self.db.execute(
                """
                UPDATE principals
                SET status='disabled'
                WHERE id=?
                """,
                (self.editor,),
            )

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.access(
                self.editor_token,
                acl.Action.READ,
            )

    def test_owner_cannot_be_disabled(self):
        with self.assertRaises(
            sqlite3.IntegrityError
        ):
            with self.transaction():
                self.db.execute(
                    """
                    UPDATE principals
                    SET status='disabled'
                    WHERE id=?
                    """,
                    (self.owner,),
                )

    def test_owner_cannot_be_added_as_member(self):
        with self.assertRaises(ValueError):
            self.grant(self.owner, "editor")

        with self.assertRaises(
            sqlite3.IntegrityError
        ):
            with self.transaction():
                self.db.execute(
                    """
                    INSERT INTO workspace_memberships
                    VALUES (?, ?, 'editor', 0)
                    """,
                    (self.workspace, self.owner),
                )

    def test_ownership_transfer(self):
        self.grant(self.editor, "editor")

        result = acl.transfer_ownership(
            self.db,
            self.owner_token,
            self.workspace,
            self.editor,
            expected_acl_version=self.version(),
        )

        self.assertEqual(
            result.role,
            acl.WorkspaceRole.OWNER,
        )

        self.assertEqual(
            result.principal_id,
            self.editor,
        )

        self.assertEqual(
            self.access(
                self.owner_token,
                acl.Action.READ,
            ).role,
            acl.WorkspaceRole.EDITOR,
        )

        with self.assertRaises(
            acl.PermissionDenied
        ):
            self.access(
                self.owner_token,
                acl.Action.MANAGE_MEMBERS,
            )

    def test_transfer_requires_existing_member(self):
        previous = self.version()

        with self.assertRaises(
            acl.ResourceNotFound
        ):
            acl.transfer_ownership(
                self.db,
                self.owner_token,
                self.workspace,
                self.viewer,
                expected_acl_version=previous,
            )

        self.assertEqual(
            self.version(), previous
        )

        self.access(
            self.owner_token,
            acl.Action.MANAGE_MEMBERS,
        )

    def test_transfer_rollback_on_audit_failure(self):
        self.grant(self.editor, "editor")
        previous = self.version()

        with patch.object(
            acl, "_audit",
            side_effect=RuntimeError("synthetic"),
        ):
            with self.assertRaises(RuntimeError):
                acl.transfer_ownership(
                    self.db,
                    self.owner_token,
                    self.workspace,
                    self.editor,
                    expected_acl_version=previous,
                )

        self.assertEqual(
            self.version(), previous
        )

        self.access(
            self.owner_token,
            acl.Action.MANAGE_MEMBERS,
        )

        self.assertEqual(
            self.access(
                self.editor_token,
                acl.Action.READ,
            ).role,
            acl.WorkspaceRole.EDITOR,
        )

    def test_acl_audit_is_scoped(self):
        self.grant(self.editor, "editor")

        event = self.db.execute(
            """
            SELECT actor_id, target_id,
                   workspace_id, result
            FROM audit_events
            WHERE action='WORKSPACE_MEMBER_SET'
            """
        ).fetchone()

        self.assertEqual(
            event,
            (
                self.owner,
                self.editor,
                self.workspace,
                "success",
            ),
        )

    def test_integrity(self):
        self.grant(self.editor, "editor")
        self.grant(self.viewer, "viewer")

        self.assertEqual(
            self.db.execute(
                "PRAGMA integrity_check"
            ).fetchall(),
            [("ok",)],
        )

        self.assertEqual(
            self.db.execute(
                "PRAGMA foreign_key_check"
            ).fetchall(),
            [],
        )


if __name__ == "__main__":
    unittest.main()
