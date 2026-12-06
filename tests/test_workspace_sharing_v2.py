import unittest
from unittest.mock import patch

import test_knowledge_api_v2 as base

from villaz_knowledge import auth_sessions as auth

from villaz_knowledge.api.knowledge_v2 import (
    open_scope_database,
)

from villaz_knowledge.api.sharing_v2 import (
    SHARING_PATHS,
)


class WorkspaceSharingTests(unittest.TestCase):

    setUp = base.KnowledgeApiV2Tests.setUp
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call
    grant = base.KnowledgeApiV2Tests.grant

    def endpoint(self, suffix):
        return f"/workspaces/{self.workspace}/{suffix}"

    def members(self, client=None):
        return self.call(
            client or self.client,
            "GET",
            self.endpoint("members"),
        )

    def update(self, role, version, status=200):
        return self.call(
            self.client,
            "PUT",
            self.endpoint(f"members/{self.other}"),
            status,
            json={
                "role": role,
                "expected_acl_version": version,
            },
        )

    def test_membership_lifecycle(self):
        version = self.members()["acl_version"]

        updated = self.update(
            "editor", version
        )

        self.assertGreater(
            updated["acl_version"], version
        )

        self.call(
            self.peer, "GET",
            f"/pages/{self.page}",
        )

        self.update("viewer", version, 409)

        updated = self.update(
            "viewer", updated["acl_version"]
        )

        self.call(
            self.peer, "GET",
            self.endpoint("management"), 403,
        )

        self.call(
            self.client, "DELETE",
            self.endpoint(f"members/{self.other}"),
            json={
                "expected_acl_version":
                    updated["acl_version"],
            },
        )

        self.call(
            self.peer, "GET",
            f"/pages/{self.page}", 404,
        )

    def test_lookup_requires_owner(self):
        params = {"username": "other"}

        result = self.call(
            self.client, "GET",
            self.endpoint("member-lookup"),
            params=params,
        )

        self.assertEqual(
            result["principal_id"], self.other
        )

        admin = self.new_client("admin")

        self.call(
            admin, "GET",
            self.endpoint("member-lookup"),
            404, params=params,
        )

        self.grant("viewer")

        self.call(
            self.peer, "GET",
            self.endpoint("member-lookup"),
            403, params=params,
        )

    def test_transfer_requires_confirmation(self):
        self.grant("editor")

        version = self.members()["acl_version"]

        body = {
            "new_owner_id": self.other,
            "confirmation": "invalid",
            "expected_acl_version": version,
        }

        self.call(
            self.client, "POST",
            self.endpoint("ownership"),
            409, json=body,
        )

        body["confirmation"] = self.other

        self.call(
            self.client, "POST",
            self.endpoint("ownership"),
            json=body,
        )

        result = self.members(self.peer)

        roles = {
            row["principal_id"]: row["role"]
            for row in result["items"]
        }

        self.assertEqual(
            roles[self.other], "owner"
        )

        self.assertEqual(
            roles[self.owner], "editor"
        )

        self.call(
            self.client, "GET",
            self.endpoint("members"), 403,
        )

    def test_workspace_audit_is_owner_only(self):
        self.grant("editor")

        result = self.call(
            self.client, "GET",
            self.endpoint("audit"),
        )

        self.assertGreater(
            result["total"], 0
        )

        self.call(
            self.peer, "GET",
            self.endpoint("audit"), 403,
        )

        admin = self.new_client("admin")

        self.call(
            admin, "GET",
            self.endpoint("audit"), 404,
        )

    def test_membership_requires_recent_authentication(self):
        version = self.members()["acl_version"]

        with patch.object(
            auth,
            "_now",
            return_value=(
                auth._now() + auth.REAUTH_SECONDS + 1
            ),
        ):
            self.update("viewer", version, 403)

        self.assertEqual(
            self.members()["acl_version"], version
        )

    def test_passive_access_state_does_not_renew_session(self):
        token = self.client.cookies.get(
            "__Host-villaz_v2_session"
        )

        with open_scope_database(self.path) as db:
            with auth._transaction(db):
                previous = auth.require_session(
                    db, token
                )

        simulated = (
            previous.idle_expires
            - auth.IDLE_SECONDS
            + 120
        )

        with patch.object(
            auth, "_now", return_value=simulated
        ):
            result = self.call(
                self.client, "GET", "/me/access-state"
            )

            self.assertIn(
                self.workspace,
                [row["id"] for row in result["workspaces"]],
            )

            with open_scope_database(self.path) as db:
                with auth._transaction(db):
                    current = auth.require_session(
                        db, token
                    )

        self.assertEqual(
            current.idle_expires,
            previous.idle_expires,
        )

    def test_sharing_route_matrix(self):
        prefix = "/workspaces/{workspace_id}"

        expected = {
            ("GET", prefix + "/members"): None,
            ("GET", prefix + "/member-lookup"): None,
            ("PUT", prefix + "/members/{principal_id}"): {
                "role": "viewer",
                "expected_acl_version": 1,
            },
            ("DELETE", prefix + "/members/{principal_id}"): {
                "expected_acl_version": 1,
            },
            ("POST", prefix + "/ownership"): {
                "new_owner_id": self.other,
                "confirmation": self.other,
                "expected_acl_version": 1,
            },
            ("GET", prefix + "/audit"): None,
        }

        actual = set()

        for route in self.app.routes:
            template = getattr(route, "path", "")

            if template in SHARING_PATHS:
                for method in route.methods:
                    key = (
                        method,
                        template.removeprefix("/api/v2"),
                    )

                    self.assertNotIn(key, actual)
                    actual.add(key)

        self.assertEqual(
            actual, set(expected)
        )

        anonymous = self.new_client()

        for (method, template), body in expected.items():
            path = template.format(
                workspace_id=self.workspace,
                principal_id=self.other,
            )

            kwargs = {
                "params": {"username": "other"}
            }

            if body is not None:
                kwargs["json"] = body

            with self.subTest(method=method, path=path):
                response = anonymous.request(
                    method, "/api/v2" + path, **kwargs
                )

                self.assertIn(
                    response.status_code, (401, 403)
                )

                self.call(
                    self.peer,
                    method,
                    path,
                    404,
                    **kwargs,
                )

        print(
            "\nRotas de compartilhamento verificadas:",
            len(actual),
        )


if __name__ == "__main__":
    unittest.main()
