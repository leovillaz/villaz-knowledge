import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from villaz_knowledge.production_config import configured_database


class ProductionConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "synthetic.sqlite3"
        self.path.touch(mode=0o600)
        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_ENV":"prd", "VILLAZ_API_V2_PRD":"1",
            "VILLAZ_AUTH_ALLOW_HTTP":"0", "VILLAZ_AUTH_ORIGIN":"https://knowledge.example.test",
            "VILLAZ_DATABASE":str(self.path), "VILLAZ_PRD_DATABASE":str(self.path),
            "VILLAZ_AUTH_DATABASE":"", "VILLAZ_DEV_ROOT":str(self.root / "dev"),
        }))

    def test_explicit_config(self):
        self.assertEqual(configured_database(), self.path)

    def test_origin_and_flags(self):
        for values in (
            {"VILLAZ_API_V2_PRD":"0"}, {"VILLAZ_ENV":"stg"},
            {"VILLAZ_AUTH_ORIGIN":"http://knowledge.example.test"},
            {"VILLAZ_AUTH_ORIGIN":"https://knowledge.example.test/"},
            {"VILLAZ_AUTH_ORIGIN":"https://knowledge.example.test:443"},
            {"VILLAZ_AUTH_ALLOW_HTTP":"1"}, {"VILLAZ_AUTH_DATABASE":"legacy.sqlite"},
            {"VILLAZ_PRD_DATABASE":"/other.sqlite"},
            {"VILLAZ_DEV_ROOT":str(self.root)},
        ):
            with self.subTest(values=values), patch.dict(os.environ, values):
                with self.assertRaises(RuntimeError):
                    configured_database()

    def test_symlink_and_hardlink(self):
        link = self.root / "link.sqlite3"
        link.symlink_to(self.path)
        with patch.dict(os.environ, {"VILLAZ_DATABASE":str(link), "VILLAZ_PRD_DATABASE":str(link)}):
            with self.assertRaises(RuntimeError):
                configured_database()
        link.unlink()
        os.link(self.path, link)
        with self.assertRaises(RuntimeError):
            configured_database()

    def test_permissions(self):
        self.path.chmod(0o644)
        with self.assertRaises(RuntimeError):
            configured_database()
        self.path.chmod(0o600)
        self.root.chmod(0o750)
        with self.assertRaises(RuntimeError):
            configured_database()

    def test_expected_path(self):
        with self.assertRaises(RuntimeError):
            configured_database(self.root / "other.sqlite3")
