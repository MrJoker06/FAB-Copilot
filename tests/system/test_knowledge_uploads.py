from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.system.support import PROJECT_DIR, isolated_system_environment

isolated_system_environment()

from fastapi.testclient import TestClient

from app.demo_data.database import db_session, get_active_defect_aliases, initialize, replace_defect_type_aliases
from app.main import app
from app.knowledge.rag import _infer_filters, search_knowledge
from app.demo_data.seed import seed_reference_data

class KnowledgeUploadsSystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seed_reference_data()

    def test_rag_returns_cited_source(self):
        results = search_knowledge("CMP 划伤 Pad Conditioner", 10)
        self.assertTrue(results)
        self.assertEqual({item["source_type"] for item in results}, {"knowledge", "case"})
        self.assertTrue(all(item["reference_id"] for item in results))
        self.assertTrue(all(item["retrieval"]["selection_reason"] for item in results))

    def test_rag_infers_chinese_process_and_defect_aliases(self):
        with patch.dict(os.environ, {"FAB_MANUFACTURING_DIRECTORY": "demo"}):
            results = search_knowledge("刻蚀设备 CD 偏移的潜在原因", 6)
            self.assertIsNone(_infer_filters("刻蚀设备 ZZ-NEVER-881 CD 偏移", None, None, None)["process_step"])
        self.assertTrue(results)
        self.assertEqual({item["source_type"] for item in results}, {"knowledge", "case"})
        self.assertTrue(all(item["retrieval"]["filters"]["process_step"] == "ETCH" for item in results))
        self.assertTrue(all(item["retrieval"]["filters"]["defect_type"] == "CD Shift" for item in results))

    def test_rag_uses_database_managed_defect_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "aliases.db"
            initialize(database_path)
            replace_defect_type_aliases("Pattern Collapse", ("pattern collapse", "图形倒塌"), database_path)
            aliases = get_active_defect_aliases(database_path)
        with patch("app.knowledge.rag.get_active_defect_aliases", return_value=aliases):
            filters = _infer_filters("光刻后出现图形倒塌", None, None, None)
        self.assertEqual(filters["defect_type"], "Pattern Collapse")

    def test_rag_gold_dataset(self):
        dataset_path = PROJECT_DIR / "evaluations" / "rag_gold.json"
        dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
        for item in dataset:
            with self.subTest(item=item["id"]):
                results = search_knowledge(item["query"], limit=6, **item.get("filters", {}))
                references = {result["reference_id"] for result in results}
                source_types = {result["source_type"] for result in results}
                self.assertTrue(references.intersection(item["expected_any"]))
                self.assertTrue(set(item.get("required_source_types", [])).issubset(source_types))
                self.assertFalse(references.intersection(item.get("forbidden", [])))

    def test_knowledge_documents_support_chunk_navigation(self):
        with TestClient(app) as client:
            documents = client.get("/api/knowledge/documents")
            self.assertEqual(documents.status_code, 200)
            self.assertGreaterEqual(len(documents.json()), 12)
            first_chunk_id = documents.json()[0]["first_chunk_id"]
            document = client.get(f"/api/knowledge/chunks/{first_chunk_id}")
            self.assertEqual(document.status_code, 200)
            self.assertEqual(document.json()["selected_chunk_id"], first_chunk_id)
            self.assertTrue(document.json()["chunks"])
            self.assertTrue(all("content" in chunk for chunk in document.json()["chunks"]))
            self.assertEqual(document.json()["document"]["status"], "Active")
            self.assertTrue(document.json()["document"]["version"])
            self.assertGreaterEqual(document.json()["document"]["authority"], 1)
            self.assertEqual(client.get("/api/knowledge/chunks/999999999").status_code, 404)

    def test_historical_cases_keep_validated_catalog_and_missing_case_404(self):
        with TestClient(app) as client:
            cases = client.get("/api/cases")
            self.assertEqual(cases.status_code, 200)
            self.assertTrue(cases.json())
            self.assertTrue(all(case["case_status"] == "Validated" for case in cases.json()))
            first_case_id = cases.json()[0]["case_id"]
            detail = client.get(f"/api/cases/{first_case_id}")
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.json()["case_id"], first_case_id)
            self.assertEqual(detail.json()["case_status"], "Validated")
            self.assertEqual(client.get("/api/cases/CASE-DOES-NOT-EXIST").status_code, 404)

    def test_retired_api_has_no_write_or_search_path(self):
        with TestClient(app) as client:
            for method, url in (("POST", "personal/documents"), ("GET","personal/jobs/events"),
                                ("GET","jobs/unknown"), ("POST","personal/search-preview"),
                                ("PATCH","personal/documents/old"), ("DELETE","personal/documents/old")):
                response = client.request(method, "/api/knowledge/" + url)
                self.assertEqual(response.status_code, 410)
                self.assertEqual(response.json()["error_code"], "PERSONAL_KNOWLEDGE_RETIRED")

    def test_shared_office_and_csv_parsers(self):
        from docx import Document
        from openpyxl import Workbook

        docx_buffer = io.BytesIO()
        docx_document = Document()
        docx_document.add_heading("ETCH-01 维护记录", level=1)
        docx_document.add_paragraph("腔体清洗完成，Particle 复测符合要求。")
        docx_document.save(docx_buffer)

        xlsx_buffer = io.BytesIO()
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "CVD-02 检查"
        sheet.append(["项目", "结果"])
        sheet.append(["膜厚均匀性", "通过"])
        workbook.save(xlsx_buffer)
        workbook.close()

        samples = (
            ("etch-maintenance.docx", docx_buffer.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "腔体清洗"),
            ("cvd-check.xlsx", xlsx_buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "膜厚均匀性"),
            ("cmp-check.csv", "项目,结果\nPad检查,通过\n".encode("utf-8"), "text/csv", "Pad检查"),
        )
        from app.knowledge.document_reader import read_document, validate
        with tempfile.TemporaryDirectory() as directory:
            for filename, content, mime_type, expected in samples:
                with self.subTest(filename=filename):
                    suffix, mime = validate(filename, content)
                    self.assertEqual(mime, mime_type)
                    path = Path(directory)/filename
                    path.write_bytes(content)
                    self.assertIn(expected, " ".join(s.content for s in read_document(path, suffix, "shared")))

    def test_historical_case_has_fixed_format(self):
        with TestClient(app) as client:
            cases = client.get("/api/cases")
            self.assertEqual(cases.status_code, 200)
            self.assertGreaterEqual(len(cases.json()), 12)
            case_id = cases.json()[0]["case_id"]
            detail = client.get(f"/api/cases/{case_id}")
            self.assertEqual(detail.status_code, 200)
            required = {
                "problem", "solution", "result", "summary", "root_cause",
                "root_cause_confidence", "validation_method", "recurrence_status",
                "approved_by", "case_status",
            }
            self.assertTrue(required.issubset(detail.json()))
            self.assertTrue(all(detail.json()[field] for field in required))

if __name__ == "__main__":
    unittest.main()
