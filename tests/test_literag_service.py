import secrets
import unittest

import httpx

from tests.literag.fixtures import DOCUMENTS, RETRIEVAL, TENANT
from tests.literag.server import serve
from tests.literag.service import PREFIX


class LiteRagServiceTests(unittest.TestCase):
    def setUp(self):
        url, self.state, self.password = self.enterContext(serve())
        self.client = self.enterContext(httpx.Client(base_url=url, trust_env=False))
        self.request_id = "wire-001"
        self.client.headers["X-Request-ID"] = self.request_id

    def login(self, employee):
        response = self.client.post("/session", json={"employee": employee, "password": self.password})
        self.assertEqual(response.status_code, 200)
        self.client.headers["Authorization"] = "Bearer " + response.json()["token"]

    def post(self, **changes):
        return self.client.post(PREFIX + "/retrieval", json={**RETRIEVAL, **changes})

    def refs(self, **changes):
        r = self.post(**changes)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.headers["X-Request-ID"], self.request_id)
        self.assertEqual(r.json()["request_id"], self.request_id)
        return {row["reference_id"] for row in r.json()["candidates"]}

    def test_roles_visible_in_same_search_and_catalog(self):
        for employee, expected in [("MOCK003", {"KB-101", "CASE-201"}), ("MOCK004", {"KB-101", "CASE-201"}),
                                   ("MOCK005", {"KB-102"}), ("MOCK006", {"KB-102"})]:
            self.login(employee)
            self.assertEqual(self.refs(), expected)
            self.assertEqual(self.refs(raw_query="交班须知"), {"KB-100"})
            self.assertEqual(self.refs(raw_query="不存在的词条"), set())
            self.assertEqual(self.refs(source_types=["knowledge"], candidate_limit=1), expected - {"CASE-201"})
            self.assertEqual(self.refs(source_types=["case"]), expected & {"CASE-201"})
            catalog = self.client.get(PREFIX + "/documents").json() + self.client.get(PREFIX + "/cases").json()
            self.assertEqual({r["reference_id"] for r in catalog}, expected | {"KB-100"})
            for path, ref in [("/chunks/101", "KB-101"), ("/chunks/102", "KB-102"), ("/cases/CASE-201", "CASE-201")]:
                detail = self.client.get(PREFIX + path)
                if ref in expected:
                    body = detail.json()
                    self.assertEqual(body.get("document", body)["reference_id"], ref)
                else:
                    self.assertEqual(detail.status_code, 404)
                    self.assertNotIn(ref, detail.text)
                    self.assertEqual(detail.json(), self.client.get(PREFIX + "/chunks/999").json())

    def test_strict_boundary_and_revocation(self):
        self.assertEqual(self.post().status_code, 401)
        self.login("MOCK003")
        self.assertEqual(self.client.get(PREFIX + "/aliases").json(), {})
        for bad in ({"source_types": ["personal"]}, {"source_types": []}, {"user_id": "MOCK005"},
                    {"source_types": ["case", "case"]}, {"candidate_limit": True}, {"candidate_limit": 51},
                    {"raw_query": "   "}, {"inferred_filters": {"access": "PH"}}):
            response = self.post(**bad)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(set(response.json()), {"error_code", "detail", "request_id", "retryable"})
        self.state.grants.accounts.pop((TENANT, "MOCK003"))
        self.assertEqual(self.post().status_code, 403)
        self.assertEqual(self.client.get(PREFIX + "/chunks/101").status_code, 403)
        expired = self.state.grants.issue(TENANT, "MOCK005", ttl=-1)
        self.client.headers["Authorization"] = "Bearer " + expired
        self.assertEqual(self.post().status_code, 401)

    def test_modified_corpus_changes_response_and_separate_instance_rejects_old_token(self):
        self.login("MOCK003")
        marker = secrets.token_hex(9)
        self.assertEqual(self.refs(raw_query=marker), set())
        documents = [(*row[:6], marker, "4") if row[2] == "KB-101" else row for row in DOCUMENTS]
        with serve(documents=documents, allow_frame=False) as (other, state, _):
            self.assertIn("'none'", self.client.get(other + "/").headers["content-security-policy"])
            self.assertEqual(self.client.get(other + PREFIX + "/documents").status_code, 401)
            self.client.base_url = other
            self.client.headers["Authorization"] = "Bearer " + state.grants.issue(TENANT, "MOCK003")
            self.assertEqual(self.refs(raw_query=marker), {"KB-101"})
            self.assertEqual(self.client.get(PREFIX + "/chunks/101").json()["document"]["version"], "4")

    def test_openapi_and_page(self):
        contract = self.client.get("/openapi.json").json()
        self.assertEqual(contract["openapi"], "3.1.1")
        self.assertEqual(set(contract["paths"]), {PREFIX + p for p in (
            "/retrieval", "/aliases", "/documents", "/chunks/{chunk_id}", "/cases", "/cases/{case_id}")})
        schema = contract["components"]["schemas"]["Retrieval"]
        self.assertEqual(set(schema["required"]), set(RETRIEVAL))
        self.assertFalse(schema["additionalProperties"])
        self.assertTrue(contract["paths"][PREFIX + "/retrieval"]["post"]["security"])
        self.assertIn("登录知识系统", self.client.get("/").text)
