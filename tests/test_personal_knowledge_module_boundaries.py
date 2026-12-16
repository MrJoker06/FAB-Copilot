"""Only shared extraction survives retirement. Legacy files are handled by explicit maintenance."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.knowledge.document_contracts import DocumentError
from app.knowledge.extractors.pdf import extract_pdf
from app.knowledge.document_storage import _storage_path


class SharedExtractionTests(unittest.TestCase):
    def test_private_paths_do_not_resolve_through_shared_root(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises((ValueError, DocumentError)):
                _storage_path("../personal/a.png", storage_root=Path(directory))

    def test_pdf_pymupdf_open_error_has_legacy_invalid_content_mapping(self):
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "readable-by-pypdf.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            with path.open("wb") as handle:
                writer.write(handle)
            fake_pymupdf = SimpleNamespace(open=lambda unused: (_ for _ in ()).throw(RuntimeError("bad")))
            with patch.dict(sys.modules, {"pymupdf": fake_pymupdf}):
                with self.assertRaises(DocumentError) as caught:
                    extract_pdf(
                        path,
                        "title",
                        max_pdf_pages=10,
                        max_rendered_pixels=1_000_000,
                        min_native_pdf_text=20,
                        extract_image_result=lambda value: None,
                    )
        self.assertEqual(caught.exception.error_code, "INVALID_FILE_CONTENT")
        self.assertEqual(caught.exception.detail, "PDF 文件已经损坏，无法解析")


if __name__ == "__main__":
    unittest.main()
