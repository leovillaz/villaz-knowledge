"""CLI migration safety and synthetic end-to-end coverage."""
import contextlib
import io
import json
import os
from unittest.mock import patch
import unittest

import test_migrate_v6 as base
from villaz_knowledge import migrate_v6


class MigrationCliTests(unittest.TestCase):
    def setUp(self):
        base.MigrationV6Tests.setUp(self)
        self.knowledge.chmod(0o600)
        self.auth.chmod(0o600)

    def run_cli(self, *extra, omit_confirmation=False):
        args = [
            "--directory", str(self.root),
            "--knowledge", self.knowledge.name,
            "--auth", self.auth.name,
            "--destination", self.destination.name,
            "--username", "legacy-admin",
            "--display-name", "Legacy Administrator",
            "--fallback-workspace-id", self.workspace,
        ]
        if not omit_confirmation:
            args.append("--confirm-isolated-offline")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = migrate_v6.main(args + list(extra))
        return code, json.loads(output.getvalue())

    def test_cli_success(self):
        before = base.MigrationV6Tests.source_hashes(self)
        code, report = self.run_cli()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["schema_version"], 6)
        self.assertEqual(before, base.MigrationV6Tests.source_hashes(self))
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o600)

    def test_cli_confirmation_required(self):
        code, report = self.run_cli(omit_confirmation=True)
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_rejects_traversal(self):
        code, _ = self.run_cli("--knowledge", "../legacy-v5.sqlite3")
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_rejects_active_configured_database(self):
        with patch.dict(os.environ, {"VILLAZ_PRD_DATABASE": str(self.knowledge)}):
            code, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_rejects_sidecar(self):
        self.knowledge.with_name(self.knowledge.name + "-wal").touch()
        code, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_rejects_hardlinked_source(self):
        os.link(self.knowledge, self.root / "alias.sqlite3")
        code, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_rejects_public_source(self):
        self.knowledge.chmod(0o644)
        code, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_rejects_symlink(self):
        alias = self.root / "alias.sqlite3"
        alias.symlink_to(self.knowledge)
        code, _ = self.run_cli("--knowledge", alias.name)
        self.assertEqual(code, 1)
        self.assertFalse(self.destination.exists())

    def test_cli_does_not_overwrite(self):
        self.destination.write_bytes(b"existing")
        code, report = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(self.destination.read_bytes(), b"existing")
        self.assertNotIn(str(self.root), str(report))
