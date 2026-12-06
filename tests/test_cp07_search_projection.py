import sqlite3
import unittest
from villaz_knowledge.search_integrity import projection_report, validate_search_projection, SearchProjectionError


class SearchProjectionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE documents(id TEXT, title TEXT, content TEXT, status TEXT);
        CREATE TABLE pages(document_id TEXT, workspace_id TEXT);
        CREATE VIRTUAL TABLE pages_search USING fts5(document_id UNINDEXED, workspace_id UNINDEXED, title, content);
        CREATE TABLE message_nodes(conversation_id TEXT, node_id TEXT, role TEXT, content_type TEXT, text_content TEXT);
        CREATE VIRTUAL TABLE message_search USING fts5(conversation_id UNINDEXED, node_id UNINDEXED, text_content);
        INSERT INTO documents VALUES ('a','active','searchable','active'), ('b','trash','not indexed','trashed');
        INSERT INTO pages VALUES ('a','w'), ('b','w');
        INSERT INTO pages_search VALUES ('a','w','active','searchable');
        INSERT INTO message_nodes VALUES ('c','n','user','text','hello'), ('c','m','system','text','hidden'),
          ('c','k','assistant','multimodal_text','   '), ('c','l','assistant','multimodal_text','visible');
        INSERT INTO message_search VALUES ('c','n','hello'), ('c','l','visible');
        """)

    def test_complete(self):
        self.assertTrue(all(x["complete"] for x in validate_search_projection(self.db).values()))
        self.assertEqual(self.db.execute("SELECT count(*) FROM pages_search WHERE pages_search MATCH 'searchable'").fetchone()[0], 1)

    def test_zero_pages_can_be_correct(self):
        self.db.execute("UPDATE documents SET status='trashed'")
        self.db.execute("DELETE FROM pages_search")
        self.assertEqual(validate_search_projection(self.db)["pages_search"]["expected"], 0)

    def test_missing_even_when_fts_internally_valid(self):
        self.db.execute("DELETE FROM pages_search")
        self.db.execute("INSERT INTO pages_search(pages_search) VALUES ('integrity-check')")
        self.assertEqual(projection_report(self.db)["pages_search"]["missing"], 1)
        with self.assertRaises(SearchProjectionError):
            validate_search_projection(self.db)

    def test_equal_count_wrong_scope(self):
        self.db.execute("UPDATE pages_search SET workspace_id='wrong'")
        row = projection_report(self.db)["pages_search"]
        self.assertEqual((row["expected"], row["actual"], row["missing"], row["extra"]), (1,1,1,1))
        self.assertFalse(row["complete"])

    def test_duplicate(self):
        self.db.execute("INSERT INTO pages_search SELECT * FROM pages_search")
        self.assertEqual(projection_report(self.db)["pages_search"]["duplicates"], 1)

    def test_messages(self):
        self.db.execute("UPDATE message_search SET text_content='wrong' WHERE node_id='n'")
        self.assertFalse(projection_report(self.db)["message_search"]["complete"])
