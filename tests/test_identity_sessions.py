import sqlite3
import unittest

from contextlib import contextmanager
from unittest.mock import patch

from villaz_knowledge.database import initialize_database
from villaz_knowledge.identity import (
    install_identity_schema,
    bootstrap_administrator,
    create_user,
)
from villaz_knowledge import auth_sessions as auth


ADMIN_PASSWORD = "synthetic-admin-password"
MEMBER_PASSWORD = "synthetic-member-password"
NEW_PASSWORD = "synthetic-new-password"
ORIGIN = "127.0.0.1"


class AuthenticationTests(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

        initialize_database(self.db)

        with self.transaction():
            install_identity_schema(self.db)
            auth.install_authentication_schema(self.db)

            self.admin = bootstrap_administrator(
                self.db,
                username="admin",
                display_name="Admin de teste",
                password=ADMIN_PASSWORD,
            )

            self.member = create_user(
                self.db,
                username="member",
                display_name="Member de teste",
                password=MEMBER_PASSWORD,
            )

    @contextmanager
    def transaction(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def admin_login(self):
        return auth.login(
            self.db, "admin",
            ADMIN_PASSWORD,
            origin=ORIGIN,
        )

    def member_login(self):
        return auth.login(
            self.db, "member",
            MEMBER_PASSWORD,
            origin=ORIGIN,
        )

    def context(self, result, **kwargs):
        with self.transaction():
            return auth.require_session(
                self.db, result.token, **kwargs
            )

    def test_independent_identities(self):
        admin = self.admin_login()
        member = self.member_login()

        self.assertEqual(
            admin.session.principal_id,
            self.admin,
        )

        self.assertEqual(
            member.session.principal_id,
            self.member,
        )

        self.assertNotEqual(
            admin.token, member.token
        )

    def test_session_token_is_hashed(self):
        result = self.admin_login()

        stored = self.db.execute(
            """
            SELECT token_hash FROM sessions
            WHERE id=?
            """,
            (result.session.session_id,),
        ).fetchone()[0]

        self.assertEqual(len(stored), 32)
        self.assertNotEqual(
            stored, result.token.encode()
        )

        self.assertNotIn(
            result.token, repr(result)
        )

    def test_unknown_and_wrong_password(self):
        for username in ("admin", "unknown"):
            with self.assertRaisesRegex(
                auth.AuthenticationDenied,
                "Credenciais inválidas",
            ):
                auth.login(
                    self.db, username,
                    "incorrect-password",
                    origin=ORIGIN,
                )

    def test_account_rate_limit(self):
        for _ in range(auth.ACCOUNT_LIMIT):
            with self.assertRaises(
                auth.AuthenticationDenied
            ):
                auth.login(
                    self.db, "admin",
                    "incorrect-password",
                    origin=ORIGIN,
                )

        with self.assertRaises(auth.RateLimited):
            self.admin_login()

    def test_origin_rate_limit(self):
        with patch.object(auth, "ORIGIN_LIMIT", 2):
            for username in ("unknown1", "unknown2"):
                with self.assertRaises(
                    auth.AuthenticationDenied
                ):
                    auth.login(
                        self.db, username,
                        "incorrect-password",
                        origin=ORIGIN,
                    )

            with self.assertRaises(auth.RateLimited):
                self.admin_login()

    def test_global_rate_limit(self):
        with patch.object(auth, "GLOBAL_LIMIT", 1):
            with self.assertRaises(
                auth.AuthenticationDenied
            ):
                auth.login(
                    self.db, "unknown",
                    "incorrect-password",
                    origin="127.0.0.2",
                )

            with self.assertRaises(auth.RateLimited):
                self.admin_login()

    def test_temporary_password_restricts_session(self):
        result = self.member_login()

        with self.assertRaises(
            auth.PasswordChangeRequired
        ):
            self.context(result)

        self.assertTrue(
            self.context(
                result,
                allow_restricted=True,
            ).must_change_password
        )

    def test_change_password_revokes_all_sessions(self):
        first = self.member_login()
        second = self.member_login()

        auth.change_password(
            self.db,
            first.token,
            MEMBER_PASSWORD,
            NEW_PASSWORD,
            origin=ORIGIN,
        )

        for result in (first, second):
            with self.assertRaises(
                auth.AuthenticationDenied
            ):
                self.context(
                    result,
                    allow_restricted=True,
                )

        new = auth.login(
            self.db, "member",
            NEW_PASSWORD,
            origin=ORIGIN,
        )

        self.assertFalse(
            self.context(new).must_change_password
        )

    def test_old_password_rejected(self):
        result = self.admin_login()

        auth.change_password(
            self.db,
            result.token,
            ADMIN_PASSWORD,
            NEW_PASSWORD,
            origin=ORIGIN,
        )

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.admin_login()

    def test_disabled_user_cannot_login(self):
        result = self.member_login()

        with self.transaction():
            self.db.execute(
                """
                UPDATE principals
                SET status='disabled'
                WHERE id=?
                """,
                (self.member,),
            )

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.member_login()

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.context(
                result,
                allow_restricted=True,
            )

    def test_reactivation_does_not_restore_session(self):
        result = self.member_login()

        with self.transaction():
            for status in ("disabled", "active"):
                self.db.execute(
                    """
                    UPDATE principals SET status=?
                    WHERE id=?
                    """,
                    (status, self.member),
                )

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.context(
                result,
                allow_restricted=True,
            )

    def test_role_change_revokes_sessions(self):
        result = self.member_login()

        with self.transaction():
            self.db.execute(
                """
                UPDATE principals
                SET global_role='administrator'
                WHERE id=?
                """,
                (self.member,),
            )

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.context(
                result,
                allow_restricted=True,
            )

    def test_absolute_expiration(self):
        result = self.admin_login()

        with patch.object(
            auth, "_now",
            return_value=result.session.absolute_expires,
        ):
            with self.assertRaises(
                auth.AuthenticationDenied
            ):
                self.context(result)

    def test_idle_expiration(self):
        result = self.admin_login()

        with patch.object(
            auth, "_now",
            return_value=result.session.idle_expires,
        ):
            with self.assertRaises(
                auth.AuthenticationDenied
            ):
                self.context(result)

    def test_idle_renewal(self):
        result = self.admin_login()
        original = result.session

        with patch.object(
            auth, "_now",
            return_value=original.last_authenticated_at + 60,
        ):
            current = self.context(
                result, renew=True
            )

        self.assertGreater(
            current.idle_expires,
            original.idle_expires,
        )

        self.assertEqual(
            current.absolute_expires,
            original.absolute_expires,
        )

    def test_recent_authentication(self):
        result = self.admin_login()

        with patch.object(
            auth, "_now",
            return_value=(
                result.session.last_authenticated_at
                + auth.REAUTH_SECONDS + 1
            ),
        ):
            with self.assertRaises(
                auth.RecentAuthenticationRequired
            ):
                auth.require_recent_authentication(
                    result.session
                )

            refreshed = auth.reauthenticate(
                self.db, result.token,
                ADMIN_PASSWORD,
                origin=ORIGIN,
            )

            auth.require_recent_authentication(
                refreshed
            )

    def test_logout_revokes_session(self):
        result = self.admin_login()

        auth.logout(self.db, result.token)

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.context(result)

    def test_session_revocation_is_scoped(self):
        admin = self.admin_login()
        member = self.member_login()

        with self.transaction():
            self.assertFalse(
                auth.revoke_session(
                    self.db,
                    self.member,
                    admin.session.session_id,
                )
            )

            self.assertEqual(
                auth.revoke_all_sessions(
                    self.db, self.member
                ),
                1,
            )

        self.context(admin)

        with self.assertRaises(
            auth.AuthenticationDenied
        ):
            self.context(
                member,
                allow_restricted=True,
            )

    def test_credential_revalidation_during_login(self):
        original_verify = auth._verify

        def verify_and_disable(password_hash, password):
            self.assertFalse(self.db.in_transaction)

            result = original_verify(
                password_hash, password
            )

            with self.transaction():
                self.db.execute(
                    """
                    UPDATE principals
                    SET status='disabled'
                    WHERE id=?
                    """,
                    (self.member,),
                )

            return result

        with patch.object(
            auth, "_verify",
            side_effect=verify_and_disable,
        ):
            with self.assertRaises(
                auth.AuthenticationDenied
            ):
                self.member_login()

        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM sessions"
            ).fetchone()[0],
            0,
        )

    def test_audit_omits_secrets(self):
        result = self.admin_login()

        auth.logout(
            self.db, result.token
        )

        events = self.db.execute(
            "SELECT * FROM audit_events"
        ).fetchall()

        self.assertEqual(len(events), 2)

        output = repr(events)

        self.assertNotIn(
            ADMIN_PASSWORD, output
        )

        self.assertNotIn(
            result.token, output
        )

        self.assertNotIn(
            "$argon2id$", output
        )

    def test_integrity(self):
        self.admin_login()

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
