import unittest

import test_knowledge_api_v2 as base


class SessionBindingTests(unittest.TestCase):

    setUp = base.KnowledgeApiV2Tests.setUp
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call

    def test_knowledge_reads_require_binding(self):
        self.client.headers.pop("X-VillaZ-CSRF")

        self.call(
            self.client, "GET",
            "/workspaces", 401,
        )

    def test_profile_reads_require_binding(self):
        self.client.headers.pop("X-VillaZ-CSRF")

        self.call(
            self.client, "GET",
            "/me/profile", 401,
        )

    def test_admin_reads_require_binding(self):
        admin = self.new_client("admin")
        admin.headers.pop("X-VillaZ-CSRF")

        self.call(
            admin, "GET",
            "/admin/users", 401,
        )

    def test_old_tab_cannot_read_new_identity(self):
        stale = self.client.headers["X-VillaZ-CSRF"]

        for path in (
            "/workspaces",
            "/me/profile",
            "/me/sessions",
            "/auth/session",
            f"/pages/{self.other_page}",
        ):
            with self.subTest(path=path):
                self.call(
                    self.peer, "GET", path, 401,
                    headers={
                        "X-VillaZ-CSRF": stale,
                    },
                )

    def test_old_tab_cannot_write_new_identity(self):
        stale = self.client.headers["X-VillaZ-CSRF"]

        response = self.peer.patch(
            "/api/v2/me/profile",
            headers={
                "X-VillaZ-CSRF": stale,
            },
            json={
                "display_name": "Invalid",
            },
        )

        self.assertEqual(response.status_code, 403)

        self.assertEqual(
            response.headers["X-VillaZ-Auth-Error"],
            "csrf",
        )

        self.assertEqual(
            self.call(
                self.peer, "GET", "/me/profile"
            )["display_name"],
            "other",
        )

    def test_bootstrap_session_without_binding(self):
        self.client.headers.pop("X-VillaZ-CSRF")

        result = self.call(
            self.client, "GET", "/auth/session"
        )

        self.assertEqual(
            result["principal_id"], self.owner
        )

        self.client.headers["X-VillaZ-CSRF"] = (
            result["csrf_token"]
        )

        self.call(
            self.client, "GET", "/workspaces"
        )


if __name__ == "__main__":
    unittest.main()
