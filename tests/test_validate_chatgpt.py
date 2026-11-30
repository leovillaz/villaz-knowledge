"""Pré-validação usando apenas arquivos sintéticos."""

import copy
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
from villaz_knowledge.validate_chatgpt import validate_files


class TestPreValidation(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, data):
        path = self.root / name
        path.write_text(data, encoding="utf-8")
        return path

    def test_counts_categories_without_database_or_mutation(self):
        good = sample("segredo-id-sintetico")
        good["title"] = "segredo-titulo-sintetico"
        bad_id = copy.deepcopy(good)
        bad_id["conversation_id"] = "diferente"
        bad_node = copy.deepcopy(good)
        bad_node["current_node"] = "ausente"
        bad_branch = copy.deepcopy(good)
        bad_branch["mapping"]["root"]["children"] = ["ausente"]
        path = self.write("conversations-000.json", json.dumps([good, bad_id, bad_node, bad_branch]))
        before = path.read_bytes()
        with patch.object(sqlite3, "connect", side_effect=AssertionError("Banco acessado")):
            report = validate_files([path])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual((report["total_conversas"], report["conversas_compativeis"], report["conversas_incompativeis"]), (4, 1, 3))
        self.assertEqual((report["total_nos"], report["total_mensagens"]), (12, 4))
        self.assertEqual(report["categorias_erros"], {"current_node": 1, "id_conversa": 1, "ramificacoes": 1})
        self.assertNotIn("segredo", json.dumps(report))
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_empty_malformed_and_multiple_files(self):
        empty = self.write("conversations-000.json", "[]")
        blank = self.write("conversations-001.json", "")
        malformed = self.write("conversations-002.json", "[")
        good = self.write("conversations-003.json", json.dumps([sample()]))
        report = validate_files([empty, blank, malformed, good])
        self.assertEqual(report["total_conversas"], 1)
        self.assertEqual(report["conversas_compativeis"], 1)
        self.assertEqual(report["arquivos_invalidos"], 2)
        self.assertEqual(report["categorias_erros"], {"arquivo_invalido": 2})

    def test_cli_aggregated_output_and_exit_status(self):
        raw = sample("segredo-id-sintetico")
        raw["title"] = "segredo-titulo-sintetico"
        path = self.write("conversations-000.json", json.dumps([raw]))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        run = subprocess.run([sys.executable, "-m", "villaz_knowledge.validate_chatgpt", str(path)],
                             capture_output=True, text=True, env=env, check=False)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stderr, "")
        self.assertNotIn("segredo", run.stdout)
        report = json.loads(run.stdout)
        self.assertEqual(report["conversas_compativeis"], 1)
        self.assertGreater(report["pico_memoria_python_bytes"], 0)
        self.assertEqual(list(self.root.iterdir()), [path])
        bad = self.write("conversations-001.json", "[")
        run = subprocess.run([sys.executable, "-m", "villaz_knowledge.validate_chatgpt", str(bad)],
                             capture_output=True, text=True, env=env, check=False)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout)["arquivos_invalidos"], 1)


if __name__ == "__main__":
    unittest.main()
