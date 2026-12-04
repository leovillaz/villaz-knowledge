import os
import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from villaz_knowledge import auth as legacy_auth
from villaz_knowledge import auth_sessions as auth
from villaz_knowledge import core

from villaz_knowledge.api.auth_v2 import (
    create_auth_test_app,
)
from villaz_knowledge.database import (
    initialize_database,
    SCHEMA_VERSION,
    check_schema,
)
from villaz_knowledge.identity import create_user
from villaz_knowledge.identity_candidate import (
    build_candidate,
    candidate_database,
    CandidateError,
    CANDIDATE_VERSION,
)


ORIGIN = "https://knowledge.example.test"
PASSWORD = "synthetic-admin-password"
MEMBER_PASSWORD = "synthetic-member-password"
NEW_PASSWORD = "synthetic-changed-password"
COOKIE = "__Host-villaz_v2_session"


class IdentityApiTests(unittest.TestCase):

    def setUp(self):
        self.root = Path(
            self.enterContext(
                tempfile.TemporaryDirectory()
            )
        )

        self.path = self.root / "candidate.sqlite3"

        self.admin = build_candidate(
            self.path,
            username="admin",
            display_name="Admin de teste",
            password=PASSWORD,
        )

        with candidate_database(self.path) as db:
            with auth._transaction(db):
                self.member = create_user(
                    db,
                    username="member",
                    display_name="Member de teste",
                    password=MEMBER_PASSWORD,
                )

        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_ENV": "dev",
            "VILLAZ_AUTH_ORIGIN": ORIGIN,
            "VILLAZ_AUTH_ALLOW_HTTP": "0",
        }))

        self.app = create_auth_test_app(self.path)
        self.client = self.enterContext(
            self.new_client()
        )

    def new_client(self):
        return TestClient(
            self.app,
            base_url=ORIGIN,
            client=("127.0.0.1", 12345),
            headers={"Origin": ORIGIN},
            follow_redirects=False,
        )

    def login(
        self,
        username="admin",
        password=PASSWORD,
        client=None,
    ):
        client = client or self.client

        result = client.post(
            "/api/v2/auth/login",
            json={
                "username": username,
                "password": password,
            },
        )

        self.assertEqual(
            result.status_code, 200, result.text
        )

        client.headers["X-VillaZ-CSRF"] = (
            result.json()["csrf_token"]
        )

        return result

    def test_login_and_secure_cookie(self):
        result = self.login()
        cookie = result.headers["set-cookie"]

        for expected in (
            COOKIE + "=",
            "HttpOnly",
            "Secure",
            "SameSite=strict",
            "Path=/",
        ):
            self.assertIn(expected, cookie)

        self.assertEqual(
            result.json()["principal_id"],
            self.admin,
        )

        self.assertEqual(
            result.headers["cache-control"],
            "no-store",
        )

        self.assertNotIn(
            self.client.cookies.get(COOKIE),
            result.text,
        )

    def test_session_requires_authentication(self):
        self.assertEqual(
            self.client.get(
                "/api/v2/auth/session"
            ).status_code,
            401,
        )

    def test_independent_clients(self):
        self.login()

        with self.new_client() as other:
            result = self.login(
                "member", MEMBER_PASSWORD, other
            )

            self.assertEqual(
                result.json()["principal_id"],
                self.member,
            )

            self.assertTrue(
                result.json()["must_change_password"]
            )

        result = self.client.get(
            "/api/v2/auth/session"
        )

        self.assertEqual(
            result.json()["principal_id"],
            self.admin,
        )

    def test_switch_account_revokes_previous_session(self):
        self.login()

        old_token = self.client.cookies.get(COOKIE)

        self.login("member", MEMBER_PASSWORD)

        self.assertNotEqual(
            self.client.cookies.get(COOKIE),
            old_token,
        )

        with self.new_client() as other:
            result = other.get(
                "/api/v2/auth/session",
                headers={
                    "Cookie": f"{COOKIE}={old_token}"
                },
            )

            self.assertEqual(
                result.status_code, 401
            )

    def test_login_requires_origin(self):
        self.client.headers.pop("Origin")

        result = self.client.post(
            "/api/v2/auth/login",
            json={
                "username": "admin",
                "password": PASSWORD,
            },
        )

        self.assertEqual(result.status_code, 403)

    def test_logout_requires_csrf(self):
        self.login()

        self.client.headers.pop("X-VillaZ-CSRF")

        result = self.client.post(
            "/api/v2/auth/logout"
        )

        self.assertEqual(result.status_code, 403)

        self.assertEqual(
            self.client.get(
                "/api/v2/auth/session"
            ).status_code,
            200,
        )

    def test_logout_revokes_session(self):
        self.login()

        result = self.client.post(
            "/api/v2/auth/logout"
        )

        self.assertEqual(result.status_code, 204)

        self.assertEqual(
            self.client.get(
                "/api/v2/auth/session"
            ).status_code,
            401,
        )

    def test_restricted_session(self):
        self.login("member", MEMBER_PASSWORD)

        result = self.client.post(
            "/api/v2/auth/reauthenticate",
            json={"password": MEMBER_PASSWORD},
        )

        self.assertEqual(result.status_code, 403)

    def test_change_temporary_password(self):
        self.login("member", MEMBER_PASSWORD)

        result = self.client.post(
            "/api/v2/me/password",
            json={
                "current_password": MEMBER_PASSWORD,
                "new_password": NEW_PASSWORD,
            },
        )

        self.assertEqual(result.status_code, 204)

        result = self.login(
            "member", NEW_PASSWORD
        )

        self.assertFalse(
            result.json()["must_change_password"]
        )

    def test_reauthentication(self):
        self.login()

        result = self.client.post(
            "/api/v2/auth/reauthenticate",
            json={"password": PASSWORD},
        )

        self.assertEqual(result.status_code, 200)

    def test_generic_login_failure(self):
        results = []

        for username in ("admin", "unknown"):
            response = self.client.post(
                "/api/v2/auth/login",
                json={
                    "username": username,
                    "password": "incorrect",
                },
            )

            self.assertEqual(
                response.status_code, 401
            )

            results.append(response.json())

        self.assertEqual(results[0], results[1])

    def test_rate_limiting_http(self):
        with patch.object(auth, "ACCOUNT_LIMIT", 1):
            for expected in (401, 429):
                result = self.client.post(
                    "/api/v2/auth/login",
                    json={
                        "username": "admin",
                        "password": "incorrect",
                    },
                )

                self.assertEqual(
                    result.status_code, expected
                )

            self.assertIn(
                "retry-after", result.headers
            )

    def test_validation_does_not_echo_password(self):
        secret = "secret-validation-fixture"

        result = self.client.post(
            "/api/v2/auth/login",
            json={
                "password": secret,
                "unexpected": secret,
            },
        )

        self.assertEqual(result.status_code, 422)
        self.assertNotIn(secret, result.text)

    def test_login_body_limit(self):
        result = self.client.post(
            "/api/v2/auth/login",
            content="x" * (16 * 1024 + 1),
            headers={
                "Content-Type": "application/json"
            },
        )

        self.assertEqual(result.status_code, 413)

    def test_v1_routes_not_mounted(self):
        for path in (
            "/api/v1/workspaces",
            "/api/v1/projects",
            "/api/v1/conversations",
            "/api/v2/workspaces",
        ):
            self.assertEqual(
                self.client.get(path).status_code,
                404,
            )

    def test_prd_mode_is_rejected(self):
        with patch.dict(os.environ, {
            "VILLAZ_ENV": "prd",
        }):
            result = self.client.post(
                "/api/v2/auth/login",
                json={
                    "username": "admin",
                    "password": PASSWORD,
                },
            )

            self.assertEqual(
                result.status_code, 403
            )


class CandidateMigrationTests(unittest.TestCase):

    def setUp(self):
        self.root = Path(
            self.enterContext(
                tempfile.TemporaryDirectory()
            )
        )

    def test_synthetic_migration(self):
        destination = self.root / "migrated.sqlite3"

        with closing(
            sqlite3.connect(":memory:")
        ) as knowledge, closing(
            sqlite3.connect(":memory:")
        ) as identity:

            initialize_database(knowledge)

            workspace = core.list_workspaces(
                knowledge
            )[0][0]

            page = core.create_page(
                knowledge,
                workspace,
                "Página sintética",
                "Conteúdo preservado",
            )

            identity.executescript(
                legacy_auth.SCHEMA
            )

            password_hash = (
                legacy_auth.PASSWORD_HASHER.hash(
                    PASSWORD
                )
            )

            with identity:
                identity.execute(
                    "PRAGMA user_version=1"
                )

                identity.execute(
                    "PRAGMA application_id="
                    f"{legacy_auth.APPLICATION_ID}"
                )

                identity.execute(
                    """
                    INSERT INTO administrator
                    (id, password_hash)
                    VALUES (1, ?)
                    """,
                    (password_hash,),
                )

                identity.execute(
                    """
                    INSERT INTO sessions
                    VALUES (?, ?, ?)
                    """,
                    (
                        b"x" * 32,
                        9999999999,
                        9999999999,
                    ),
                )

            admin = build_candidate(
                destination,
                username="admin",
                display_name="Administrador migrado",
                legacy_knowledge=knowledge,
                legacy_identity=identity,
            )

            with candidate_database(destination) as db:

                self.assertEqual(
                    db.execute(
                        "PRAGMA user_version"
                    ).fetchone()[0],
                    CANDIDATE_VERSION,
                )

                self.assertEqual(
                    core.get_page(
                        db, page["document_id"]
                    )["content"],
                    "Conteúdo preservado",
                )

                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM sessions"
                    ).fetchone()[0],
                    0,
                )

                result = auth.login(
                    db, "admin", PASSWORD,
                    origin="127.0.0.1",
                )

                self.assertEqual(
                    result.session.principal_id,
                    admin,
                )

                self.assertEqual(
                    db.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchall(),
                    [],
                )

                self.assertEqual(
                    db.execute(
                        "PRAGMA integrity_check"
                    ).fetchall(),
                    [("ok",)],
                )

                with self.assertRaises(ValueError):
                    check_schema(db)

            self.assertEqual(
                knowledge.execute(
                    "PRAGMA user_version"
                ).fetchone()[0],
                SCHEMA_VERSION,
            )

            self.assertEqual(
                identity.execute(
                    "SELECT count(*) FROM sessions"
                ).fetchone()[0],
                1,
            )

    def test_candidate_never_overwrites(self):
        path = self.root / "existing.sqlite3"
        path.write_bytes(b"preserve")

        with self.assertRaises(FileExistsError):
            build_candidate(
                path,
                username="admin",
                display_name="Teste",
                password=PASSWORD,
            )

        self.assertEqual(
            path.read_bytes(),
            b"preserve",
        )

    def test_reject_normal_v5(self):
        path = self.root / "v5.sqlite3"
        path.touch(mode=0o600)

        with closing(sqlite3.connect(path)) as db:
            initialize_database(db)

        with self.assertRaises(CandidateError):
            create_auth_test_app(path)

    def test_reject_file_backed_migration_source(self):
        source = self.root / "source.sqlite3"
        target = self.root / "candidate.sqlite3"

        with closing(
            sqlite3.connect(source)
        ) as knowledge, closing(
            sqlite3.connect(":memory:")
        ) as identity:

            initialize_database(knowledge)

            with self.assertRaises(CandidateError):
                build_candidate(
                    target,
                    username="admin",
                    display_name="Teste",
                    legacy_knowledge=knowledge,
                    legacy_identity=identity,
                )

        self.assertFalse(target.exists())

    def test_concurrent_credential_revocation(self):
        path = self.root / "concurrent.sqlite3"

        build_candidate(
            path,
            username="admin",
            display_name="Teste",
            password=PASSWORD,
        )

        with candidate_database(path) as first:
            with auth._transaction(first):
                member = create_user(
                    first,
                    username="member",
                    display_name="Teste",
                    password=MEMBER_PASSWORD,
                )

            original = auth._verify

            def verify_and_disable(password_hash, password):
                result = original(
                    password_hash, password
                )

                with candidate_database(path) as second:
                    with auth._transaction(second):
                        second.execute(
                            """
                            UPDATE principals
                            SET status='disabled'
                            WHERE id=?
                            """,
                            (member,),
                        )

                return result

            with patch.object(
                auth, "_verify",
                side_effect=verify_and_disable,
            ):
                with self.assertRaises(
                    auth.AuthenticationDenied
                ):
                    auth.login(
                        first, "member",
                        MEMBER_PASSWORD,
                        origin="127.0.0.1",
                    )

            self.assertEqual(
                first.execute(
                    "SELECT count(*) FROM sessions"
                ).fetchone()[0],
                0,
            )


if __name__ == "__main__":
    unittest.main()
