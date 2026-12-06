import unittest
from uuid import uuid4

import test_knowledge_api_v2 as base
from villaz_knowledge import lifecycle, schema_v6, auth_sessions as auth
from villaz_knowledge.api.knowledge_v2 import open_scope_database


class AuditViewTests(unittest.TestCase):
    create_user = base.KnowledgeApiV2Tests.create_user
    new_client = base.KnowledgeApiV2Tests.new_client
    call = base.KnowledgeApiV2Tests.call
    grant = base.KnowledgeApiV2Tests.grant

    def setUp(self):
        base.KnowledgeApiV2Tests.setUp(self)
        lifecycle.migrate_candidate(self.path)
        with open_scope_database(self.path) as db:
            schema_v6.promote_candidate(db)
        self.administrator = self.new_client('admin')
        self.call(self.administrator, 'POST', '/admin/users', 201, json={
            'username': 'audit-new', 'display_name': 'Audit New',
            'password': 'synthetic-long-password'})
        self.grant('viewer')

    def test_admin_resolution_and_filters(self):
        data = self.call(self.administrator, 'GET', '/admin/audit', params={
            'action': 'ACCOUNT_CREATED', 'q': 'audit-new', 'result': 'success'})
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['counts'], {'success': 1, 'denied': 0})
        event = data['items'][0]
        self.assertEqual(event['actor_username'], 'admin')
        self.assertEqual(event['target_username'], 'audit-new')
        self.assertEqual(event['target_display_name'], 'Audit New')
        self.assertEqual(self.call(self.administrator, 'GET', '/admin/audit', params={
            'action': 'WORKSPACE_MEMBER_SET'})['total'], 0)
        self.assertEqual(self.call(self.administrator, 'GET', '/admin/audit', params={'q': '%'})['total'], 0)
        self.assertEqual(self.call(self.administrator, 'GET', '/admin/audit', params={'q': "' OR 1=1 --"})['total'], 0)
        self.assertEqual(self.call(self.administrator, 'GET', '/admin/audit', params={
            'action': 'ACCOUNT_CREATED', 'since': event['occurred_at'], 'until': event['occurred_at']+1})['total'], 1)
        self.assertEqual(self.call(self.administrator, 'GET', '/admin/audit', params={
            'until': event['occurred_at']-1, 'action': 'ACCOUNT_CREATED'})['total'], 0)
        self.call(self.administrator, 'GET', '/admin/audit', 422, params={'since': 10, 'until': 9})

    def test_workspace_scope_and_names(self):
        path = f'/workspaces/{self.workspace}/audit'
        data = self.call(self.client, 'GET', path, params={'action':'WORKSPACE_MEMBER_SET', 'q':'other'})
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['items'][0]['actor_username'], 'owner')
        self.assertEqual(data['items'][0]['target_username'], 'other')
        self.call(self.peer, 'GET', path, 403, params={'q':'owner'})
        self.call(self.administrator, 'GET', path, 404, params={'q':'owner'})
        page = self.call(self.client, 'GET', path, params={'action':'PAGE_CREATED'})
        self.assertTrue(page['items'])
        self.assertIsNone(page['items'][0]['target_username'])
        self.assertNotIn('Segredo sintético', repr(page))

    def test_denied_target_not_resolved_or_searchable(self):
        with open_scope_database(self.path) as db, db:
            db.execute('INSERT INTO audit_events(id,occurred_at,actor_id,action,target_id,result,correlation_id,workspace_id) VALUES(?,?,?,?,?,?,?,NULL)',
                (str(uuid4()), auth._now(), None, 'ACCOUNT_CREATED', self.other, 'denied', str(uuid4())))
        rows = self.call(self.administrator, 'GET', '/admin/audit', params={'action':'ACCOUNT_CREATED','result':'denied'})
        self.assertEqual(rows['total'], 1)
        self.assertIsNone(rows['items'][0]['target_username'])
        self.assertIsNone(rows['items'][0]['target_id'])
        self.assertEqual(self.call(self.administrator, 'GET', '/admin/audit', params={'result':'denied','q':'other'})['total'], 0)
        self.call(self.peer, 'GET', '/admin/audit', 403, params={'result':'denied'})

    def test_counts_and_pagination_use_same_filters(self):
        rows = self.call(self.administrator, 'GET', '/admin/audit', params={'result':'success','limit':1})
        second = self.call(self.administrator, 'GET', '/admin/audit', params={'result':'success','limit':1,'offset':1})
        self.assertGreater(rows['total'], 1)
        self.assertEqual(rows['counts'], second['counts'])
        self.assertNotEqual(rows['items'][0]['id'], second['items'][0]['id'])
