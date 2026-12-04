import sqlite3
import unittest

from villaz_knowledge.auth import PASSWORD_HASHER
from villaz_knowledge.database import initialize_database
from villaz_knowledge.identity import (
    IdentityConflict,
    bootstrap_administrator,
    create_user,
    get_user,
    install_identity_schema,
    normalize_username,
)


class IdentityFoundationTests(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

        initialize_database(self.db)

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            install_identity_schema(self.db)

            self.admin = bootstrap_administrator(
                self.db,
                username="Administrator",
                display_name="Administrador de teste",
                password="synthetic-admin-test-password",
            )

    def member(self, username="test.member"):
        return create_user(
            self.db,
            username=username,
            display_name="Usuário de teste",
            password="synthetic-member-test-password",
        )

    def test_schema_and_integrity(self):
        self.assertEqual(
            self.db.execute(
                "PRAGMA user_version"
            ).fetchone()[0],
            5,
        )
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

    def test_bootstrap_only_once(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            with self.assertRaises(IdentityConflict):
                bootstrap_administrator(
                    self.db,
                    username="other.admin",
                    display_name="Outro administrador",
                    password="synthetic-other-test-password",
                )

    def test_create_member(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            identifier = self.member()

        user = get_user(self.db, identifier)

        self.assertEqual(user["global_role"], "member")
        self.assertEqual(user["status"], "active")
        self.assertEqual(user["must_change_password"], 1)
        self.assertNotIn("password_hash", user)

    def test_argon2_password(self):
        value = self.db.execute(
            """
            SELECT password_hash
            FROM credentials
            WHERE principal_id=?
            """,
            (self.admin,),
        ).fetchone()[0]

        self.assertTrue(value.startswith("$argon2id$"))

        self.assertTrue(
            PASSWORD_HASHER.verify(
                value,
                "synthetic-admin-test-password",
            )
        )

    def test_username_normalization(self):
        self.assertEqual(
            normalize_username("  TEST.User  "),
            "test.user",
        )

        for value in ("ab", "a b", "ação", "", "/admin"):
            with self.assertRaises(ValueError):
                normalize_username(value)

    def test_username_duplicate(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.member("Test.Member")

            with self.assertRaises(IdentityConflict):
                self.member("test.member")

    def test_last_administrator_protected(self):
        for column, value in (
            ("status", "disabled"),
            ("global_role", "member"),
        ):
            with self.subTest(column=column):

                with self.assertRaises(
                    sqlite3.IntegrityError
                ):
                    with self.db:
                        self.db.execute(
                            f"""
                            UPDATE principals
                            SET {column}=?
                            WHERE id=?
                            """,
                            (value, self.admin),
                        )

        self.assertEqual(
            get_user(self.db, self.admin)["status"],
            "active",
        )

    def test_second_administrator_allows_demotion(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            create_user(
                self.db,
                username="second.admin",
                display_name="Segundo administrador",
                password="synthetic-second-test-password",
                global_role="administrator",
            )

            self.db.execute(
                """
                UPDATE principals
                SET global_role='member'
                WHERE id=?
                """,
                (self.admin,),
            )

        self.assertEqual(
            get_user(self.db, self.admin)["global_role"],
            "member",
        )

    def test_principal_cannot_be_deleted(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute(
                    "DELETE FROM principals WHERE id=?",
                    (self.admin,),
                )

    def test_rollback_preserves_consistency(self):
        self.db.execute("BEGIN IMMEDIATE")
        identifier = self.member()
        self.db.rollback()

        for table in (
            "principals",
            "users",
            "credentials",
        ):
            column = (
                "id"
                if table == "principals"
                else "principal_id"
            )

            self.assertIsNone(
                self.db.execute(
                    f"""
                    SELECT 1 FROM {table}
                    WHERE {column}=?
                    """,
                    (identifier,),
                ).fetchone()
            )

    def test_requires_external_transaction(self):
        with self.assertRaises(RuntimeError):
            self.member()

    def test_password_policy(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            with self.assertRaises(ValueError):
                create_user(
                    self.db,
                    username="short.password",
                    display_name="Teste",
                    password="short",
                )


if __name__ == "__main__":
    unittest.main()
