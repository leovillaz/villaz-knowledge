"""Testes da interface provisória com dados sintéticos."""
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge.storage import open_database
from villaz_knowledge.knowledge import create_document, update_document
from villaz_knowledge import core

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


@unittest.skipIf(AppTest is None, 'Streamlit não instalado')
class TestCoreUI(unittest.TestCase):
    def test_duplicate_workspace_message_preserves_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with closing(open_database(path)):
                pass
            with patch.dict(os.environ, {'VILLAZ_DATABASE': str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
                app.sidebar.radio[0].set_value('Páginas').run()
                next(x for x in app.text_input if x.label == 'Novo workspace').set_value(' PRINCIPAL ')
                next(x for x in app.button if x.label == 'Criar workspace').click().run()
                self.assertEqual(app.error[0].value, 'Já existe um workspace com esse nome.')
                self.assertEqual(next(x for x in app.text_input if x.label == 'Novo workspace').value, ' PRINCIPAL ')
                self.assertEqual(len(app.exception), 0)

    def test_filter_and_navigation_between_references(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with closing(open_database(path)) as db:
                first = create_document(db, 'Origem', 'texto')['id']
                second = create_document(db, 'Destino', 'texto')['id']
                workspace = core.list_workspaces(db)[0][0]
                tag = core.create_tag(db, workspace, 'Filtro')
                core.link_tag(db, first, tag)
                core.link_reference(db, first, second)
            with patch.dict(os.environ, {'VILLAZ_DATABASE': str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
                app.sidebar.radio[0].set_value('Páginas').run()
                next(x for x in app.selectbox if x.label == 'Filtrar por tag').select(tag).run()
                self.assertEqual(next(x for x in app.selectbox if x.label == 'Páginas').options, ['Origem'])
                next(x for x in app.button if x.label == 'Abrir página referenciada').click().run()
                self.assertEqual(next(x for x in app.text_input if x.label == 'Título').value, 'Destino')
                next(x for x in app.button if x.label == 'Abrir página de backlink').click().run()
                self.assertEqual(next(x for x in app.text_input if x.label == 'Título').value, 'Origem')
                self.assertEqual(len(app.exception), 0)

    def test_successive_saves_and_conflicting_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with closing(open_database(path)) as db:
                identifier = create_document(db, 'Página', 'original')['id']
            with patch.dict(os.environ, {'VILLAZ_DATABASE': str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
                app.sidebar.radio[0].set_value('Páginas').run()
                for value in ('primeiro', 'segundo'):
                    next(x for x in app.text_area if x.label == 'Markdown').set_value(value)
                    next(x for x in app.button if x.label == 'Salvar página').click().run()
                with closing(open_database(path)) as db:
                    update_document(db, identifier, 3, title='Página', content='edição concorrente', expected_generation=3)
                next(x for x in app.text_area if x.label == 'Markdown').set_value('rascunho preservado')
                next(x for x in app.button if x.label == 'Salvar página').click().run()
                self.assertEqual(next(x for x in app.text_area if x.label == 'Markdown').value, 'rascunho preservado')
                self.assertTrue(app.error)
                self.assertEqual(len(app.exception), 0)

    def test_move_and_restore_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with closing(open_database(path)) as db:
                parent = create_document(db, 'Pai sintético', '')['id']
                child = create_document(db, 'Filho sintético', 'original')['id']
            with patch.dict(os.environ, {'VILLAZ_DATABASE': str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
                app.sidebar.radio[0].set_value('Páginas').run()
                next(x for x in app.selectbox if x.label == 'Páginas').select(child).run()
                next(x for x in app.selectbox if x.label == 'Mover para').select(parent)
                next(x for x in app.button if x.label == 'Mover página').click().run()
                self.assertEqual(len(app.exception), 0)
                next(x for x in app.text_area if x.label == 'Markdown').set_value('alterado')
                next(x for x in app.button if x.label == 'Salvar página').click().run()
                next(x for x in app.selectbox if x.label == 'Revisão').select(1).run()
                next(x for x in app.checkbox if x.label == 'Confirmar exclusão das revisões posteriores').check().run()
                next(x for x in app.button if x.label == 'Restaurar conteúdo da revisão').click().run()
                self.assertEqual(len(app.exception), 0)
            with closing(open_database(path)) as db:
                self.assertEqual(db.execute('SELECT parent_id FROM pages WHERE document_id=?', (child,)).fetchone()[0], parent)
                self.assertEqual(db.execute('SELECT content, revision FROM documents WHERE id=?', (child,)).fetchone(), ('original', 1))

    def test_tags_references_and_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with closing(open_database(path)) as db:
                first = create_document(db, 'Origem', 'texto')['id']
                second = create_document(db, 'Destino', 'texto')['id']
                db.execute("INSERT INTO conversations (id, title, raw_json) VALUES ('c', 'Conversa sintética', '{}')")
                db.commit()
            with patch.dict(os.environ, {'VILLAZ_DATABASE': str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
                app.sidebar.radio[0].set_value('Páginas').run()
                next(x for x in app.selectbox if x.label == 'Páginas').select(first).run()
                next(x for x in app.text_input if x.label == 'Nova tag').set_value('Sintética')
                next(x for x in app.button if x.label == 'Criar tag').click().run()
                next(x for x in app.button if x.label == 'Associar tag').click().run()
                next(x for x in app.selectbox if x.label == 'Página referenciada').select(second)
                next(x for x in app.button if x.label == 'Adicionar referência').click().run()
                next(x for x in app.button if x.label == 'Associar conversa').click().run()
                self.assertEqual(len(app.exception), 0)
            with closing(open_database(path)) as db:
                self.assertEqual(db.execute('SELECT source_id, target_id FROM page_references').fetchall(), [(first, second)])
                self.assertEqual(db.execute('SELECT page_id, conversation_id FROM page_conversations').fetchall(), [(first, 'c')])
                self.assertEqual(db.execute('SELECT page_id FROM page_tags').fetchall(), [(first,)])

    def test_create_edit_search_and_trash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with closing(open_database(path)):
                pass
            with patch.dict(os.environ, {'VILLAZ_DATABASE': str(path)}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
                app.sidebar.radio[0].set_value('Páginas').run()
                next(x for x in app.text_input if x.label == 'Título da nova página').set_value('Página sintética')
                next(x for x in app.button if x.label == 'Criar página').click().run()
                self.assertEqual(len(app.exception), 0)
                next(x for x in app.text_area if x.label == 'Markdown').set_value('Conteúdo pesquisável')
                next(x for x in app.button if x.label == 'Salvar página').click().run()
                self.assertEqual(len(app.exception), 0)
                next(x for x in app.text_input if x.label == 'Pesquisar páginas').set_value('pesquisavel').run()
                self.assertTrue(any('Página sintética' in x.value for x in app.text))
                next(x for x in app.button if x.label == 'Enviar página à lixeira').click().run()
                self.assertEqual(len(app.exception), 0)
                self.assertTrue(any(x.label == 'Recuperar página' for x in app.button))
                next(x for x in app.button if x.label == 'Recuperar página').click().run()
                self.assertEqual(len(app.exception), 0)
