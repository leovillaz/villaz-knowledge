"""Fluxos da interface com SQLite temporário e conteúdo sintético."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge.knowledge import create_document, create_project, get_document, update_document
from villaz_knowledge.storage import open_database
from villaz_knowledge.web_knowledge import open_domain_database

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


class TestWriteConnection(unittest.TestCase):
    def test_existing_v2_only_and_historical_tables_protected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db.sqlite"
            with self.assertRaises(FileNotFoundError):
                open_domain_database(path)
            self.assertFalse(path.exists())
            with closing(open_database(path)):
                pass
            with closing(open_domain_database(path)) as db:
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute("DELETE FROM conversations")
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute("PRAGMA foreign_keys=OFF")
                self.assertTrue(create_project(db, "Sintético"))
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA user_version=1")
            with self.assertRaises(ValueError):
                open_domain_database(path)


@unittest.skipIf(AppTest is None, "Streamlit não instalado")
class TestWebKnowledge(unittest.TestCase):
    def test_projects_and_documents_workflow(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db.sqlite"
            with closing(open_database(path)):
                pass
            with patch.dict(os.environ, {"VILLAZ_DATABASE": str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
                app.sidebar.radio[0].set_value("Projetos").run()
                app.text_input[0].set_value("Projeto sintético")
                app.text_area[0].set_value("Descrição inicial")
                app.button[0].click().run()
                self.assertEqual(len(app.exception), 0)
                app.text_input[1].set_value("Projeto editado")
                app.button[1].click().run()
                app.checkbox[0].check().run()
                app.button[2].click().run()
                self.assertTrue(any("Arquivado" in x.value for x in app.caption))
                app.button[2].click().run()
                self.assertTrue(any("Ativo" in x.value for x in app.caption))
                app.sidebar.radio[0].set_value("Documentos").run()
                app.text_input[0].set_value("Documento sintético")
                app.text_area[0].set_value("# Início")
                with closing(open_database(path)) as db:
                    project_id = db.execute("SELECT id FROM projects").fetchone()[0]
                app.selectbox[0].select(project_id)
                app.button[0].click().run()
                self.assertEqual(len(app.exception), 0)
                app.text_area[1].set_value('**Alterado** ![img](https://example.invalid/a)').run()
                self.assertTrue(any('&#33;[img]' in x.value for x in app.markdown))
                self.assertTrue(all(not x.proto.allow_html for x in app.markdown))
                next(b for b in app.button if b.label == "Salvar documento").click().run()
                self.assertEqual(len(app.exception), 0)
                app.selectbox[-1].select(1).run()
                self.assertTrue(any("# Início" in x.value for x in app.markdown))
                next(x for x in app.checkbox if "recuperação" in x.label).check().run()
                next(b for b in app.button if b.label == "Recuperar revisão").click().run()
                self.assertEqual(len(app.exception), 0)
                next(x for x in app.checkbox if "lixeira" in x.label).check().run()
                next(b for b in app.button if b.label == "Enviar à lixeira").click().run()
                next(b for b in app.button if b.label == "Restaurar da lixeira").click().run()
                self.assertEqual(len(app.exception), 0)
                app.sidebar.radio[0].set_value("Pesquisa").run()
                self.assertEqual(app.text_input[0].label, "Pesquisar mensagens")
            with closing(open_database(path)) as db:
                doc = db.execute("SELECT title, content, project_id, status, revision FROM documents").fetchone()
                self.assertEqual((doc[0], doc[1], doc[3], doc[4]), ("Documento sintético", "# Início", "active", 5))
                self.assertIsNotNone(doc[2])

    def test_edit_conflict_does_not_lose_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db.sqlite"
            with closing(open_database(path)) as db:
                doc = create_document(db, "Teste", "Original")
            with patch.dict(os.environ, {"VILLAZ_DATABASE": str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
                app.sidebar.radio[0].set_value("Documentos").run()
                app.text_area[1].set_value("Rascunho local").run()
                with closing(open_database(path)) as db:
                    update_document(db, doc["id"], 1, title="Teste", content="Outra edição")
                next(b for b in app.button if b.label == "Salvar documento").click().run()
                self.assertTrue(any("Conflito" in x.value for x in app.error))
                self.assertEqual(app.text_area[1].value, "Rascunho local")
            with closing(open_database(path)) as db:
                self.assertEqual(get_document(db, doc["id"])["content"], "Outra edição")
