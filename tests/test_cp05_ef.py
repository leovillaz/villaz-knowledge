import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
import test_migrate_v6_dataset as dataset
import test_knowledge_links_v2 as links
from villaz_knowledge import lifecycle, schema_v6, schema_integrity
from villaz_knowledge.identity import create_user
from test_workspace_search_v2 import conversation
from villaz_knowledge import auth_sessions as auth, core, knowledge, import_v6_cli as cli
from villaz_knowledge.api import write
from villaz_knowledge.content_database import content_database
from villaz_knowledge.domain_database import open_domain_database
from villaz_knowledge.identity_candidate import candidate_database


class ConfigTests(unittest.TestCase):
    def test_explicit_dev_root(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'VILLAZ_DEV_ROOT': tmp}):
            self.assertEqual(write.dev_root(), Path(tmp).resolve())

    def test_invalid_dev_root(self):
        for path in ('relative', '/', ''):
            with self.subTest(path=path), patch.dict(os.environ, {'VILLAZ_DEV_ROOT': path}):
                with self.assertRaises(HTTPException):
                    write.dev_root()

    def test_prd_rejected_inside_dev_even_via_hardlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prd = root / 'prd.sqlite3'
            prd.touch()
            alias = root / 'alias.sqlite3'
            os.link(prd, alias)
            for db in (prd, alias):
                with self.subTest(db=db.name), patch.dict(os.environ, {
                    'VILLAZ_ENV': 'dev', 'VILLAZ_DEV_ROOT': tmp,
                    'VILLAZ_PRD_DATABASE': str(prd), 'VILLAZ_DATABASE': str(db),
                }):
                    with self.assertRaises(HTTPException) as caught:
                        with write.writable_database():
                            pass
                    self.assertEqual(caught.exception.status_code, 403)

    def test_legacy_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(write.dev_root(), write.DEV_ROOT)


class StreamingTests(unittest.TestCase):
    def test_chunk_boundaries(self):
        raw = [conversation('one', text='é' * 200), conversation('two')]
        with patch.object(cli, 'CHUNK', 7):
            self.assertEqual(list(cli.iter_records(io.StringIO(json.dumps(raw, ensure_ascii=False)))), raw)

    def test_invalid_arrays(self):
        for raw in ('[]', '{}', '[{},]', '[{}] trailing', '[{"a":1,"a":2}]', '[{"a":NaN}]', '[{'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                list(cli.iter_records(io.StringIO(raw)))

    def test_bounded_record(self):
        with patch.object(cli, 'CHUNK', 10), patch.object(cli, 'MAX_RECORD_CHARS', 30):
            with self.assertRaises(ValueError):
                list(cli.iter_records(io.StringIO('[{"a":"' + 'x' * 100 + '"}]')))


class FinalImportTests(unittest.TestCase):
    migrate = dataset.RepresentativeMigrationTests.migrate
    source_hashes = dataset.RepresentativeMigrationTests.source_hashes
    insert_conversation = dataset.RepresentativeMigrationTests.insert_conversation

    def setUp(self):
        dataset.RepresentativeMigrationTests.setUp(self)
        self.migrate()
        self.input = self.root / 'import.json'
        self.input.touch(mode=0o600)
        self.output = self.root / 'imported.sqlite3'

    def run_import(self, **kwargs):
        args = dict(username='legacy-admin', password=dataset.base.PASSWORD,
                    workspace_id=self.workspace, confirm_isolated=True)
        args.update(kwargs)
        return cli.import_copy(self.root, self.destination.name, self.input.name, self.output.name, **args)

    def test_large_import_and_no_source_changes(self):
        # 250 conversations > API limit of 100; 20 MiB of actual JSON input.
        self.input.write_text(json.dumps([conversation(f'new-{i}', text='bulkneedle ' + 'x'*84000) for i in range(250)]))
        before = self.destination.read_bytes()
        result = self.run_import()
        self.assertEqual(result['imported'], 250)
        self.assertEqual(self.destination.read_bytes(), before)
        with candidate_database(self.output, version=6) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM conversations').fetchone()[0], 253)
            self.assertEqual(db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'bulkneedle'").fetchone()[0], 250)
            self.assertEqual(db.execute('SELECT count(*) FROM sessions WHERE revoked_at IS NULL').fetchone()[0], 0)

    def test_invalid_tail_no_publication(self):
        self.input.write_text('[' + json.dumps(conversation('new-1')) + ', broken]')
        before = self.destination.read_bytes()
        with self.assertRaises(ValueError):
            self.run_import()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.destination.read_bytes(), before)
        self.assertFalse(list(self.root.glob('.import-v6-*')))

    def test_duplicate_id_conflict_no_publication(self):
        self.input.write_text(json.dumps([conversation('new-1'), conversation('new-1', text='changed')]))
        with self.assertRaises(ValueError):
            self.run_import()
        self.assertFalse(self.output.exists())

    def test_wrong_password_no_publication(self):
        self.input.write_text(json.dumps([conversation('new-1')]))
        with self.assertRaises(auth.AuthenticationDenied):
            self.run_import(password='wrong-password')
        self.assertFalse(self.output.exists())

    def test_composite_fk_even_without_scope_triggers(self):
        with candidate_database(self.destination, version=6) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('DROP TRIGGER scope_page_conversations_insert')
                db.execute('DROP TRIGGER scope_conversation_projects_insert')
                for query, params in (
                    ('INSERT INTO page_conversations VALUES (?, ?, ?, ?)', (self.history, 'conversation-a', 'synthetic', self.workspace_b)),
                    ('INSERT INTO conversation_projects VALUES (?, ?, ?, ?)', (self.project_b, 'conversation-a', 'synthetic', self.workspace_b)),
                ):
                    with self.assertRaisesRegex(sqlite3.IntegrityError, 'FOREIGN KEY'):
                        db.execute(query, params)
            finally:
                db.rollback()

    def test_v5_domain_version_read_only(self):
        with closing(open_domain_database(self.knowledge)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 5)
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute('PRAGMA user_version=6')
            core.link_conversation(db, self.page, 'conversation-free')
            knowledge.link_conversation_project(db, 'conversation-free', self.project_a)

    def test_link_writes_on_v6(self):
        with content_database(self.destination, writable=True) as db:
            with auth._transaction(db):
                core.link_conversation(db, self.page, 'conversation-free')
                knowledge.link_conversation_project(db, 'conversation-free', self.project_a)
        with candidate_database(self.destination, version=6) as db:
            self.assertEqual(db.execute('SELECT workspace_id FROM page_conversations WHERE page_id=?', (self.page,)).fetchone()[0], self.workspace)
            self.assertEqual(db.execute('SELECT workspace_id FROM conversation_projects WHERE conversation_id=?', ('conversation-free',)).fetchone()[0], self.workspace)


    def test_viewer_cannot_import(self):
        self.input.write_text(json.dumps([conversation('new-1')]))
        with candidate_database(self.destination, version=6) as db:
            with auth._transaction(db):
                peer = create_user(db, username='import-viewer', display_name='Viewer',
                                   password=dataset.base.PASSWORD, must_change_password=False)
                db.execute("INSERT INTO workspace_memberships(workspace_id, principal_id, role, created_at) VALUES (?, ?, 'viewer', unixepoch())", (self.workspace, peer))
        with self.assertRaises(PermissionError):
            self.run_import(username='import-viewer')
        self.assertFalse(self.output.exists())

    def test_duplicate_same_content_skips(self):
        record = conversation('new-1')
        self.input.write_text(json.dumps([record, record]))
        self.assertEqual(self.run_import(), {'imported': 1, 'skipped': 1, 'conflicts': 0})

    def test_final_requires_composite_structure(self):
        with candidate_database(self.destination, version=6) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('DROP TABLE page_conversations')
                db.execute('CREATE TABLE page_conversations (page_id TEXT, conversation_id TEXT, created_at TEXT, workspace_id TEXT NOT NULL)')
                with self.assertRaisesRegex(schema_integrity.SchemaIntegrityError, 'missing_final_composite_fk'):
                    schema_integrity.validate_final_constraints(db)
            finally:
                db.rollback()


class FinalLinksApiTests(unittest.TestCase):
    create_user = links.ManagementApiTests.create_user
    new_client = links.ManagementApiTests.new_client
    call = links.ManagementApiTests.call
    grant = links.ManagementApiTests.grant
    page_version = links.ManagementApiTests.page_version
    new_conversation = links.ManagementApiTests.new_conversation
    test_conversation_links_are_scoped = links.ManagementApiTests.test_conversation_links_are_scoped

    def setUp(self):
        links.ManagementApiTests.setUp(self)
        lifecycle.migrate_candidate(self.path)
        with candidate_database(self.path, version=6005) as db:
            schema_v6.promote_candidate(db)
