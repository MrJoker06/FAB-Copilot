"""DK-01 independent wire expectations for the governed Tool."""

import json
import unittest
from dataclasses import asdict

from app.tools.knowledge_search.contracts import KnowledgeSearchInput, prepare_search
from tests.literag.fixtures import RETRIEVAL, TOOL_REQUEST


class DutyKnowledgeContractTests(unittest.TestCase):
    def test_business_input_and_wire_query_are_distinct(self):
        query = KnowledgeSearchInput.from_arguments(TOOL_REQUEST).resolve()
        _, request, _ = prepare_search(query, {})
        self.assertEqual(json.loads(json.dumps(asdict(request))), RETRIEVAL)
        self.assertEqual(query.limit, 5)
        for bad in ({"user_id": "MOCK003"}, {"tenant_id": "other"}, {"url": "https://example.invalid"},
                    {"candidate_limit": 99}, {"source_types": []}, {"source_types": ["case", "case"]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                KnowledgeSearchInput.from_arguments({**TOOL_REQUEST, **bad})
