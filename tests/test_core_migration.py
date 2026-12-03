"""Migração do Knowledge Core exercitada apenas com SQLite sintético."""

import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge import core_schema
from villaz_knowledge.database import initialize_database
from villaz_knowledge.revision_schema import migrate_v4_to_v5


class CoreMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        fixture = Path(__file__).parent / 'fixtures' / 'schema_v3.sql'
        self.db.executescript(fixture.read_text(encoding='utf-8'))
        self.addCleanup(self.db.close)

    def create_v3_document(self, identifier, title, content, status='active'):
        now = '2025-01-01T00:00:00+00:00'
        self.db.execute('INSERT INTO documents VALUES (?, ?, ?, NULL, ?, ?, ?, 1)',
                        (identifier, title, content, now, now, status))
        self.db.execute('INSERT INTO document_revisions VALUES (?, 1, ?, ?, NULL, ?, ?)',
                        (identifier, title, content, status, now))
        self.db.commit()
        return identifier

    def test_migration_preserves_documents_history_and_message_index(self):
        active = self.create_v3_document('ativo', 'Título', 'Conteúdo de teste')
        self.create_v3_document('lixeira', 'Descartado', 'Outro texto', 'trashed')
        self.db.execute("INSERT INTO conversations (id, title, raw_json) VALUES ('c', 'Conversa', '{\"origem\":true}')")
        self.db.execute("INSERT INTO message_nodes (conversation_id, node_id, role, content_type, text_content) VALUES ('c', 'n', 'user', 'text', 'pesquisa original')")
        self.db.commit()
        documents = self.db.execute('SELECT * FROM documents ORDER BY id').fetchall()
        revisions = self.db.execute('SELECT * FROM document_revisions ORDER BY document_id, revision').fetchall()
        core_schema.migrate_v3_to_v4(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], 4)
        self.assertEqual(self.db.execute('SELECT * FROM documents ORDER BY id').fetchall(), documents)
        self.assertEqual(self.db.execute('SELECT * FROM document_revisions ORDER BY document_id, revision').fetchall(), revisions)
        self.assertEqual(self.db.execute('SELECT count(*) FROM pages').fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT document_id FROM pages_search WHERE pages_search MATCH 'conteudo'").fetchall(), [(active,)])
        self.assertEqual(self.db.execute("SELECT node_id FROM message_search WHERE message_search MATCH 'original'").fetchall(), [('n',)])
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_new_and_migrated_schema_have_same_structure_and_default_workspace(self):
        core_schema.migrate_v3_to_v4(self.db)
        migrate_v4_to_v5(self.db)
        with sqlite3.connect(':memory:') as fresh:
            initialize_database(fresh)
            def schema(connection):
                return connection.execute("""SELECT type, name, tbl_name, sql FROM sqlite_master
                    WHERE sql IS NOT NULL ORDER BY type, name""").fetchall()
            self.assertEqual(schema(self.db), schema(fresh))
            self.assertEqual(self.db.execute('SELECT name FROM workspaces').fetchall(), [('Principal',)])
            self.assertEqual(fresh.execute('SELECT name FROM workspaces').fetchall(), [('Principal',)])
            self.assertEqual(fresh.execute('PRAGMA user_version').fetchone()[0], 5)

    def test_ddl_failure_rolls_back_schema_and_version(self):
        def fail_after_first_statement(connection):
            connection.execute(core_schema.CORE_SCHEMA[0])
            raise RuntimeError('falha sintética')
        with patch.object(core_schema, 'create_core_schema', side_effect=fail_after_first_statement):
            with self.assertRaises(RuntimeError):
                core_schema.migrate_v3_to_v4(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], 3)
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='workspaces'").fetchone())

    def test_page_search_tracks_edits_trash_restore_and_rollback(self):
        identifier = self.create_v3_document('original', 'Original', 'primeiro conteúdo')
        core_schema.migrate_v3_to_v4(self.db)
        self.db.execute('BEGIN')
        self.db.execute("UPDATE documents SET content='texto atualizado' WHERE id=?", (identifier,))
        self.assertEqual(self.db.execute("SELECT document_id FROM pages_search WHERE pages_search MATCH 'atualizado'").fetchall(), [(identifier,)])
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT document_id FROM pages_search WHERE pages_search MATCH 'primeiro'").fetchall(), [(identifier,)])
        self.db.execute("UPDATE documents SET status='trashed' WHERE id=?", (identifier,))
        self.assertEqual(self.db.execute('SELECT count(*) FROM pages_search').fetchone()[0], 0)
        self.db.execute("UPDATE documents SET status='active' WHERE id=?", (identifier,))
        self.assertEqual(self.db.execute('SELECT document_id FROM pages_search').fetchall(), [(identifier,)])

    def test_migration_requires_foreign_keys_enabled(self):
        self.db.execute('PRAGMA foreign_keys=OFF')
        with self.assertRaises(ValueError):
            core_schema.migrate_v3_to_v4(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], 3)

    def test_rebuild_index_excludes_trash_and_respects_outer_rollback(self):
        active = self.create_v3_document('ativo', 'Título', 'Conteúdo de teste')
        self.create_v3_document('lixeira', 'Lixeira', 'Não indexar', 'trashed')
        core_schema.migrate_v3_to_v4(self.db)
        self.db.execute('DELETE FROM pages_search')
        self.db.commit()
        self.db.execute('BEGIN')
        core_schema.rebuild_pages_search(self.db)
        self.assertEqual(self.db.execute('SELECT document_id FROM pages_search').fetchall(), [(active,)])
        self.db.execute('ROLLBACK')
        self.assertEqual(self.db.execute('SELECT document_id FROM pages_search').fetchall(), [])
        core_schema.rebuild_pages_search(self.db)
        self.assertEqual(self.db.execute('SELECT document_id FROM pages_search').fetchall(), [(active,)])

    def test_rejects_existing_transaction_and_incompatible_objects(self):
        self.db.execute('BEGIN')
        with self.assertRaises(ValueError):
            core_schema.migrate_v3_to_v4(self.db)
        self.db.rollback()
        self.db.execute('CREATE TABLE pages (id TEXT)')
        self.db.commit()
        with self.assertRaises(ValueError):
            core_schema.migrate_v3_to_v4(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], 3)

    def test_rejects_missing_or_invalid_original_trigger_without_changes(self):
        self.db.execute('DROP TRIGGER document_revisions_no_update')
        self.db.execute('CREATE TRIGGER document_revisions_no_update AFTER UPDATE ON document_revisions BEGIN SELECT 1; END')
        self.db.commit()
        with self.assertRaisesRegex(ValueError, 'Trigger v3 incompatível'):
            core_schema.migrate_v3_to_v4(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], 3)
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='workspaces'").fetchone())

    def test_rejects_lookalike_table_without_v3_constraints(self):
        self.db.execute('DROP TABLE conversation_projects')
        self.db.execute('CREATE TABLE conversation_projects (project_id TEXT, conversation_id TEXT, created_at TEXT)')
        self.db.commit()
        with self.assertRaisesRegex(ValueError, 'Chave primária v3 incompatível'):
            core_schema.migrate_v3_to_v4(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], 3)
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='workspaces'").fetchone())


if __name__ == '__main__':
    unittest.main()
