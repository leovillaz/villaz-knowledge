"""Testes da CLI de importação com dados exclusivamente sintéticos."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_chatgpt_importer import sample
from villaz_knowledge.import_chatgpt_cli import run_import
from villaz_knowledge.storage import open_database


class TestImportCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "conversations-000.json"
        self.database = self.root / "experimental.sqlite"
        self.raw = sample("segredo-id-sintetico")
        self.raw["title"] = "segredo-titulo-sintetico"
        self.source.write_text(json.dumps([self.raw]), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        return subprocess.run([sys.executable, "-m", "villaz_knowledge.import_chatgpt_cli", *map(str, args)],
                              env=env, capture_output=True, text=True, check=False)

    def test_import_report_fts_integrity_and_privacy(self):
        before = self.source.read_bytes()
        result = self.cli("--database", self.database, self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("segredo", result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["importacao"]["imported"], 1)
        self.assertEqual((report["conversas_no_banco"], report["nos_no_banco"]), (1, 3))
        self.assertTrue(report["integridade_ok"])
        self.assertEqual(report["erros_chaves_estrangeiras"], 0)
        if sys.platform.startswith("linux"):
            self.assertGreater(report["pico_rss_bytes"], 0)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'progresso'").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.source.read_bytes(), before)

    def test_existing_database_rejected_reimport_and_conflict(self):
        self.assertEqual(self.cli("--database", self.database, self.source).returncode, 0)
        before = self.database.read_bytes()
        rejected = self.cli("--database", self.database, self.source)
        self.assertEqual(rejected.returncode, 1)
        self.assertEqual(self.database.read_bytes(), before)
        same = self.cli("--database", self.database, "--reimport", self.source)
        self.assertEqual(same.returncode, 0)
        self.assertEqual(json.loads(same.stdout)["importacao"]["skipped"], 1)
        changed = dict(self.raw, title="alterado")
        self.source.write_text(json.dumps([changed]), encoding="utf-8")
        conflict = self.cli("--database", self.database, "--reimport", self.source)
        self.assertEqual(conflict.returncode, 1)
        self.assertEqual(json.loads(conflict.stdout)["importacao"]["conflicts"], 1)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(json.loads(db.execute("SELECT raw_json FROM conversations").fetchone()[0]), self.raw)
            self.assertEqual(db.execute("SELECT count(*) FROM message_nodes").fetchone()[0], 3)

    def test_input_cannot_be_database(self):
        original = self.source.read_bytes()
        result = self.cli("--database", self.source, "--reimport", self.source)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.source.read_bytes(), original)

    def test_failed_conversation_rolls_back_all_rows(self):
        db = open_database(self.database)
        db.execute("""CREATE TRIGGER fail_synthetic BEFORE INSERT ON message_nodes
                      WHEN NEW.node_id = 'b' BEGIN SELECT RAISE(ABORT, 'falha'); END""")
        db.close()
        result = self.cli("--database", self.database, "--reimport", self.source)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("segredo", result.stdout + result.stderr)
        with sqlite3.connect(self.database) as db:
            for table in ("conversations", "message_nodes", "message_search"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_reimport_requires_existing_database(self):
        with self.assertRaises(ValueError):
            run_import(self.database, [self.source], reimport=True)
        self.assertFalse(self.database.exists())

    def test_unavailable_rss(self):
        with patch("villaz_knowledge.import_chatgpt_cli.sys.platform", "unsupported"):
            from villaz_knowledge.import_chatgpt_cli import peak_rss_bytes
            self.assertIsNone(peak_rss_bytes())


if __name__ == "__main__":
    unittest.main()
