import unittest

from unittest.mock import patch

import test_knowledge_api_v2 as base

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge.api.knowledge_v2 import (
    open_scope_database,
)


PASSWORD = base.PASSWORD
TEMP_PASSWORD = "synthetic-temporary-password"
NEW_PASSWORD = "synthetic-new-account-password"


class AdministrationTests(unittest.TestCase):

    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call

    def setUp(self):
        base.KnowledgeApiV2Tests.setUp(self)
        self.administrator = self.new_client("admin")

    def account(self, principal_id):
        users = self.call(
            self.administrator, "GET", "/admin/users"
        )

        return next(
            row for row in users["items"]
            if row["id"] == principal_id
        )

    def create_account(self, username="newmember"):
        return self.call(
            self.administrator,
            "POST",
            "/admin/users",
            201,
            json={
                "username": username,
                "display_name": "Synthetic Member",
                "password": TEMP_PASSWORD,
            },
        )

    def login_with(self, username, password):
        client = self.new_client()

        result = self.call(
            client, "POST", "/auth/login",
            json={
                "username": username,
                "password": password,
            },
        )

        client.headers["X-VillaZ-CSRF"] = (
            result["csrf_token"]
        )

        return client

    def access_body(
        self, account, *,
        role=None, status=None,
    ):
        return {
            "global_role": (
                role or account["global_role"]
            ),
            "status": status or account["status"],
            "expected_credential_version": (
                account["credential_version"]
            ),
        }

    def test_admin_user_list_has_no_secrets(self):
        result = self.call(
            self.administrator, "GET", "/admin/users"
        )

        self.assertEqual(result["total"], 3)

        for account in result["items"]:
            self.assertNotIn("password_hash", account)
            self.assertNotIn("token_hash", account)

    def test_account_creation_requires_password_change(self):
        account = self.create_account()

        self.assertTrue(
            account["must_change_password"]
        )

        self.assertNotIn("password_hash", account)

        member = self.login_with(
            "newmember", TEMP_PASSWORD
        )

        self.call(
            member, "GET", "/me/profile", 403
        )

        response = member.post(
            "/api/v2/me/password",
            json={
                "current_password": TEMP_PASSWORD,
                "new_password": NEW_PASSWORD,
            },
        )

        self.assertEqual(
            response.status_code, 204, response.text
        )

        member = self.login_with(
            "newmember", NEW_PASSWORD
        )

        self.assertEqual(
            self.call(
                member, "GET", "/me/profile"
            )["id"],
            account["id"],
        )

    def test_duplicate_username_rejected(self):
        self.create_account()

        self.call(
            self.administrator,
            "POST",
            "/admin/users",
            409,
            json={
                "username": "NEWMEMBER",
                "display_name": "Duplicate",
                "password": TEMP_PASSWORD,
            },
        )

    def test_reset_revokes_previous_session(self):
        current = self.account(self.owner)

        result = self.call(
            self.administrator,
            "POST",
            f"/admin/users/{self.owner}/reset-password",
            json={
                "password": TEMP_PASSWORD,
                "expected_credential_version": (
                    current["credential_version"]
                ),
            },
        )

        self.assertTrue(
            result["must_change_password"]
        )

        self.assertGreater(
            result["credential_version"],
            current["credential_version"],
        )

        self.call(
            self.client, "GET", "/auth/session", 401
        )

        owner = self.login_with(
            "owner", TEMP_PASSWORD
        )

        self.call(
            owner, "GET", "/workspaces", 403
        )

    def test_stale_credential_version_rejected(self):
        account = self.create_account()

        body = self.access_body(
            account, role="administrator"
        )

        path = f"/admin/users/{account['id']}"

        self.call(
            self.administrator, "PATCH", path,
            json=body,
        )

        self.call(
            self.administrator, "PATCH", path, 409,
            json=body,
        )

    def test_role_change_revokes_sessions(self):
        current = self.account(self.owner)

        self.call(
            self.administrator,
            "PATCH",
            f"/admin/users/{self.owner}",
            json=self.access_body(
                current, role="administrator"
            ),
        )

        self.call(
            self.client, "GET", "/auth/session", 401
        )

    def test_disable_owner_is_blocked(self):
        current = self.account(self.owner)

        self.call(
            self.administrator,
            "PATCH",
            f"/admin/users/{self.owner}",
            409,
            json=self.access_body(
                current, status="disabled"
            ),
        )

        self.assertEqual(
            self.account(self.owner)["status"],
            "active",
        )

    def test_self_demotion_is_blocked(self):
        current = self.account(self.admin)

        self.call(
            self.administrator,
            "PATCH",
            f"/admin/users/{self.admin}",
            409,
            json=self.access_body(
                current, role="member"
            ),
        )

    def test_disable_and_reactivate_account(self):
        account = self.create_account()

        member = self.login_with(
            "newmember", TEMP_PASSWORD
        )

        path = f"/admin/users/{account['id']}"

        disabled = self.call(
            self.administrator, "PATCH", path,
            json=self.access_body(
                account, status="disabled"
            ),
        )

        self.call(
            member, "GET", "/auth/session", 401
        )

        self.call(
            self.administrator, "PATCH", path,
            json=self.access_body(
                disabled, status="active"
            ),
        )

        self.call(
            member, "GET", "/auth/session", 401
        )

    def test_sensitive_operation_requires_reauthentication(self):
        current = self.account(self.owner)

        simulated = auth._now() + auth.REAUTH_SECONDS + 1

        with patch.object(
            auth, "_now", return_value=simulated
        ):
            self.call(
                self.administrator,
                "POST",
                f"/admin/users/{self.owner}/reset-password",
                403,
                json={
                    "password": TEMP_PASSWORD,
                    "expected_credential_version": (
                        current["credential_version"]
                    ),
                },
            )

    def test_profile_update_does_not_change_role(self):
        result = self.call(
            self.client, "PATCH", "/me/profile",
            json={
                "display_name": "Owner Updated",
                "email": "owner@example.test",
            },
        )

        self.assertEqual(
            result["display_name"], "Owner Updated"
        )

        self.assertEqual(
            result["global_role"], "member"
        )

        self.call(
            self.client, "PATCH", "/me/profile", 422,
            json={
                "display_name": "Invalid",
                "global_role": "administrator",
            },
        )

    def test_session_list_and_revocation_are_scoped(self):
        own = self.call(
            self.client, "GET", "/me/sessions"
        )

        foreign = self.call(
            self.peer, "GET", "/me/sessions"
        )

        self.assertTrue(
            all(
                row["principal_id"] == self.owner
                for row in own["items"]
            )
        )

        foreign_id = foreign["items"][0]["id"]

        self.call(
            self.client,
            "DELETE",
            f"/me/sessions/{foreign_id}",
            404,
        )

        current = next(
            row for row in own["items"]
            if row["current"]
        )

        self.call(
            self.client,
            "DELETE",
            f"/me/sessions/{current['id']}",
        )

        self.call(
            self.client, "GET", "/auth/session", 401
        )

    def test_admin_can_revoke_all_account_sessions(self):
        result = self.call(
            self.administrator,
            "POST",
            f"/admin/users/{self.owner}/revoke-sessions",
        )

        self.assertGreaterEqual(
            result["revoked"], 1
        )

        self.call(
            self.client, "GET", "/auth/session", 401
        )

        self.call(
            self.peer, "GET", "/auth/session"
        )

    def test_global_audit_excludes_workspace_events(self):
        self.create_account()

        result = self.call(
            self.administrator, "GET", "/admin/audit",
            params={"limit": 100},
        )

        actions = {
            row["action"] for row in result["items"]
        }

        self.assertIn("ACCOUNT_CREATED", actions)
        self.assertNotIn("PAGE_CREATED", actions)
        self.assertNotIn("WORKSPACE_CREATED", actions)

        self.assertNotIn(
            TEMP_PASSWORD, repr(result)
        )

    def test_admin_audit_failure_rolls_back_account(self):
        with patch.object(
            auth, "_audit",
            side_effect=RuntimeError("synthetic"),
        ):
            self.call(
                self.administrator,
                "POST",
                "/admin/users",
                503,
                json={
                    "username": "rollbackuser",
                    "display_name": "Rollback",
                    "password": TEMP_PASSWORD,
                },
            )

        with open_scope_database(self.path) as db:
            self.assertIsNone(
                db.execute("""
                    SELECT principal_id FROM users
                    WHERE username='rollbackuser'
                """).fetchone()
            )

    def test_admin_route_matrix(self):
        """Inventário explícito das novas rotas."""

        expected = {
            ("GET", "/admin/users"): None,
            ("POST", "/admin/users"): {
                "username": "matrixuser",
                "display_name": "Matrix",
                "password": TEMP_PASSWORD,
            },
            ("PATCH", "/admin/users/{principal_id}"): {
                "global_role": "member",
                "status": "disabled",
                "expected_credential_version": 1,
            },
            (
                "POST",
                "/admin/users/{principal_id}/reset-password",
            ): {
                "password": TEMP_PASSWORD,
                "expected_credential_version": 1,
            },
            ("GET", "/admin/sessions"): None,
            ("DELETE", "/admin/sessions/{session_id}"): None,
            (
                "POST",
                "/admin/users/{principal_id}/revoke-sessions",
            ): None,
            ("GET", "/admin/audit"): None,
            ("GET", "/me/access-state"): None,
            ("GET", "/me/profile"): None,
            ("PATCH", "/me/profile"): {
                "display_name": "Matrix",
            },
            ("GET", "/me/sessions"): None,
            ("DELETE", "/me/sessions/{session_id}"): None,
        }

        actual = set()

        for route in self.app.routes:
            path = getattr(route, "path", "")

            if path.startswith((
                "/api/v2/admin/",
                "/api/v2/me/",
            )) and path != "/api/v2/me/password":
                for method in route.methods:
                    key = (
                        method,
                        path.removeprefix("/api/v2"),
                    )

                    self.assertNotIn(key, actual)
                    actual.add(key)

        self.assertEqual(actual, set(expected))

        anonymous = self.new_client()

        for (method, template), body in expected.items():
            path = template.format(
                principal_id=self.other,
                session_id="missing",
            )

            kwargs = (
                {"json": body}
                if body is not None else {}
            )

            with self.subTest(method=method, path=path):
                response = anonymous.request(
                    method,
                    "/api/v2" + path,
                    **kwargs,
                )

                self.assertIn(
                    response.status_code, (401, 403)
                )

                if path.startswith("/admin/"):
                    self.call(
                        self.client,
                        method,
                        path,
                        403,
                        **kwargs,
                    )

        print(
            "\nRotas administrativas e pessoais verificadas:",
            len(actual),
        )


if __name__ == "__main__":
    unittest.main()
