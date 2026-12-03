"""Operações sintéticas do domínio Knowledge Core."""
import sqlite3
import tempfile
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from villaz_knowledge import core, knowledge
from villaz_knowledge.database import initialize_database
from villaz_knowledge.queries import InvalidSearch, search_pages


class CoreDomainTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        initialize_database(self.db)
        self.addCleanup(self.db.close)
        self.workspace = core.list_workspaces(self.db)[0][0]

    def test_workspace_name_normalization_and_sqlite_constraint(self):
        core.create_workspace(self.db, '  Café  ')
        self.assertIn('Café', [name for _, name in core.list_workspaces(self.db)])
        for name in ('Café', 'CAFÉ', ' café ', 'Cafe\u0301'):
            with self.subTest(name=name), self.assertRaises(core.DuplicateWorkspace):
                core.create_workspace(self.db, name)
        for name in ('', '  \t'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                core.create_workspace(self.db, name)
        core.create_workspace(self.db, 'Cafeteria')
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO workspaces VALUES ('other', 'Outro', 'café', 'now', 'now')")

    def test_concurrent_workspace_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with sqlite3.connect(path) as db:
                initialize_database(db)
            barrier = threading.Barrier(2)
            def create(name):
                with sqlite3.connect(path, timeout=5) as db:
                    db.execute('PRAGMA foreign_keys=ON')
                    barrier.wait(timeout=5)
                    try:
                        core.create_workspace(db, name)
                        return 'created'
                    except core.DuplicateWorkspace:
                        return 'duplicate'
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(create, ('Café', ' CAFE\u0301 ')))
            self.assertCountEqual(results, ['created', 'duplicate'])
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM workspaces WHERE name_key='café'").fetchone()[0], 1)

    def test_tree_order_and_cycle_rejection(self):
        root = core.create_page(self.db, self.workspace, 'Raiz')
        child = core.create_page(self.db, self.workspace, 'Filho', parent=root['document_id'])
        second = core.create_page(self.db, self.workspace, 'Outro')
        core.move_page(self.db, second['document_id'], root['document_id'], 0)
        self.assertEqual([r[0] for r in core.list_pages(self.db, self.workspace) if r[1] == root['document_id']],
                         [second['document_id'], child['document_id']])
        with self.assertRaises(ValueError):
            core.move_page(self.db, root['document_id'], child['document_id'], 0)
        self.assertIsNone(core.get_page(self.db, root['document_id'])['parent_id'])

    def test_cross_workspace_relations_and_backlinks(self):
        workspace = core.create_workspace(self.db, 'Outro')
        first = core.create_page(self.db, self.workspace, 'Primeira')['document_id']
        second = core.create_page(self.db, self.workspace, 'Segunda')['document_id']
        other = core.create_page(self.db, workspace, 'Outro')['document_id']
        core.link_reference(self.db, first, second)
        self.assertEqual(core.references(self.db, second, backlinks=True), [(first, 'Primeira')])
        with self.assertRaises(sqlite3.IntegrityError):
            core.link_reference(self.db, first, other)
        tag = core.create_tag(self.db, self.workspace, 'Café')
        core.link_tag(self.db, first, tag)
        with self.assertRaises(sqlite3.IntegrityError):
            core.create_tag(self.db, self.workspace, 'Cafe\u0301')
        with self.assertRaises(sqlite3.IntegrityError):
            core.link_tag(self.db, other, tag)

    def test_trash_hierarchy_and_restore_to_root(self):
        parent = core.create_page(self.db, self.workspace, 'Pai')['document_id']
        child = core.create_page(self.db, self.workspace, 'Filho', parent=parent)['document_id']
        with self.assertRaises(ValueError):
            knowledge.set_document_status(self.db, parent, 1, 'trashed', expected_generation=1)
        knowledge.set_document_status(self.db, child, 1, 'trashed', expected_generation=1)
        knowledge.set_document_status(self.db, parent, 1, 'trashed', expected_generation=1)
        with self.assertRaises(ValueError):
            core.restore_page(self.db, child, 2, expected_generation=2)
        restored = core.restore_page(self.db, child, 2, parent=None, expected_generation=2)
        self.assertEqual((restored['status'], restored['parent_id'], restored['revision']), ('active', None, 3))

    def test_trashed_pages_do_not_accept_new_links_and_backlinks_hide(self):
        first = core.create_page(self.db, self.workspace, 'Primeira')['document_id']
        second = core.create_page(self.db, self.workspace, 'Segunda')['document_id']
        tag = core.create_tag(self.db, self.workspace, 'teste')
        self.db.execute("INSERT INTO conversations(id, title) VALUES ('c', 'Sintética')")
        self.db.commit()
        core.link_reference(self.db, first, second)
        knowledge.set_document_status(self.db, second, 1, 'trashed', expected_generation=1)
        self.assertEqual(core.references(self.db, first), [])
        with self.assertRaises(ValueError):
            core.link_tag(self.db, second, tag)
        with self.assertRaises(ValueError):
            core.link_conversation(self.db, second, 'c')
        core.restore_page(self.db, second, 2, expected_generation=2)
        self.assertEqual(core.references(self.db, first), [(second, 'Segunda')])

    def test_restore_revision_keeps_current_trash_status(self):
        page = core.create_page(self.db, self.workspace, 'Inicial', 'conteúdo')['document_id']
        knowledge.update_document(self.db, page, 1, title='Outro', content='novo', expected_generation=1)
        knowledge.set_document_status(self.db, page, 2, 'trashed', expected_generation=2)
        restored = knowledge.restore_revision(self.db, page, 3, 1, expected_generation=3)
        self.assertEqual((restored['title'], restored['status'], restored['revision']), ('Inicial', 'trashed', 1))

    def test_tree_write_requires_exclusive_writer_reservation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            with sqlite3.connect(path, timeout=0) as first, sqlite3.connect(path, timeout=0) as second:
                initialize_database(first)
                second.execute('PRAGMA foreign_keys=ON')
                workspace = core.list_workspaces(first)[0][0]
                page = core.create_page(first, workspace, 'Página')['document_id']
                first.execute('BEGIN IMMEDIATE')
                with self.assertRaises(sqlite3.OperationalError):
                    core.move_page(second, page, None, 0)
                first.rollback()
                self.assertIsNone(core.move_page(second, page, None, 0)['parent_id'])

    def test_projects_and_conversation_sources_preserve_original(self):
        project = knowledge.create_project(self.db, 'Projeto')
        page = core.create_page(self.db, self.workspace, 'Página', project_id=project['id'])['document_id']
        self.db.execute("INSERT INTO conversations (id, title, raw_json) VALUES ('c', 'Conversa', '{\"original\":true}')")
        self.db.commit()
        core.link_conversation(self.db, page, 'c')
        self.assertEqual(core.conversations(self.db, page), [('c', 'Conversa')])
        core.unlink_conversation(self.db, page, 'c')
        self.assertEqual(self.db.execute("SELECT raw_json FROM conversations WHERE id='c'").fetchone()[0], '{"original":true}')
        knowledge.set_project_status(self.db, project['id'], 'archived')
        self.assertEqual(knowledge.update_document(self.db, page, 1, title='Novo', content='', expected_generation=1)['project_id'], project['id'])
        with self.assertRaises(ValueError):
            core.create_page(self.db, self.workspace, 'Outro', project_id=project['id'])
        other = core.create_page(self.db, self.workspace, 'Sem projeto')['document_id']
        with self.assertRaises(ValueError):
            knowledge.update_document(self.db, other, 1, title='Sem projeto', content='', project_id=project['id'], expected_generation=1)

    def test_page_search_filters_workspace_trash_and_invalid_input(self):
        page = core.create_page(self.db, self.workspace, 'Café', 'palavra de busca')['document_id']
        other = core.create_workspace(self.db, 'Outro')
        core.create_page(self.db, other, 'Outro', 'palavra')
        self.assertEqual([row[0] for row in search_pages(self.db, self.workspace, 'palavra')], [page])
        self.assertEqual([row[0] for row in search_pages(self.db, self.workspace, 'cafe')], [page])
        self.assertEqual(search_pages(self.db, self.workspace, ''), [])
        with self.assertRaises(InvalidSearch):
            search_pages(self.db, self.workspace, '"')
        knowledge.set_document_status(self.db, page, 1, 'trashed', expected_generation=1)
        self.assertEqual(search_pages(self.db, self.workspace, 'palavra'), [])


if __name__ == '__main__':
    unittest.main()
