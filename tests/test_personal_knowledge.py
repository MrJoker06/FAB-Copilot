from __future__ import annotations

import sqlite3
import unittest

from app.persistence.migrations import _migrate_personal_knowledge_tags_source


class PersonalKnowledgeTagTests(unittest.TestCase):
    def test_legacy_tags_source_migration_is_one_time(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE personal_knowledge_documents (document_id TEXT, tags_json TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO personal_knowledge_documents VALUES (?, ?)",
            [("human", '["maintained"]'), ("automatic", "[]")],
        )
        _migrate_personal_knowledge_tags_source(connection)
        sources = dict(connection.execute(
            "SELECT document_id, tags_source FROM personal_knowledge_documents"
        ))
        self.assertEqual(sources, {"human": "user", "automatic": "auto"})
        connection.execute("UPDATE personal_knowledge_documents SET tags_json = '[\"ETCH\"]' WHERE document_id = 'automatic'")
        _migrate_personal_knowledge_tags_source(connection)
        self.assertEqual(
            connection.execute("SELECT tags_source FROM personal_knowledge_documents WHERE document_id = 'automatic'").fetchone()[0],
            "auto",
        )
