"""Shared document parsing. Keep optional OCR native libraries out of the web process."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from dataclasses import asdict
from pathlib import Path

from .document_contracts import DocumentError, ExtractedSection
from .document_storage import MAX_OCR_IMAGE_PIXELS, MAX_OCR_PDF_PAGES, MAX_OCR_RENDERED_PIXELS, _validate_file
from .extractors import extract_sections
from .ocr import OCRResult, OCRUnavailableError, extract_image_result
from .ocr_quality import OCRObservation

_ocr_slot = threading.Lock()


def validate(filename, data):
    return _validate_file(filename, data, max_ocr_pdf_pages=MAX_OCR_PDF_PAGES,
                          max_ocr_image_pixels=MAX_OCR_IMAGE_PIXELS, max_ocr_rendered_pixels=MAX_OCR_RENDERED_PIXELS)


def extract(path, suffix, title, *, native_only=False):
    return extract_sections(path, suffix, title, max_pdf_pages=MAX_OCR_PDF_PAGES,
                            max_image_pixels=MAX_OCR_IMAGE_PIXELS, max_rendered_pixels=MAX_OCR_RENDERED_PIXELS,
                            extract_image_result=None if native_only else extract_image_result)


def _worker():
    import contextlib
    raw = json.load(sys.stdin)
    # Native engines may print diagnostics. Only the final JSON crosses the boundary.
    with contextlib.redirect_stdout(sys.stderr):
        try:
            sections = extract(Path(raw["path"]), raw["suffix"], raw["title"])
            payload = {"sections": [asdict(s) for s in sections]}
        except DocumentError as error:
            payload = {"error": [error.status_code, error.error_code, error.detail, error.retryable]}
    print(json.dumps(payload, ensure_ascii=True))


def _unavailable():
    return DocumentError(503, "OCR_UNAVAILABLE", "离线 OCR 不可用，请上传文字版资料或联系管理员。", True)


def read_document(path: Path, suffix: str, title: str):
    if suffix not in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        try:
            return extract(path, suffix, title, native_only=True)
        except OCRUnavailableError:
            pass
    if os.environ.get("FAB_SHARED_OCR", "auto").strip().lower() not in ("auto", "on"):
        raise _unavailable()
    command = [
        sys.executable, "-I", "-B", "-X", "utf8", "-c",
        "import sys; sys.path.insert(0,sys.argv[1]); from app.knowledge.document_reader import _worker; _worker()",
        str(Path(__file__).resolve().parents[2]),
    ]
    request = json.dumps({"path": str(path.resolve()), "suffix": suffix, "title": title})
    try:
        with _ocr_slot:
            process = subprocess.run(command, input=request.encode("ascii"), timeout=120,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        response = json.loads(process.stdout.splitlines()[-1])
        if error := response.get("error"):
            raise DocumentError(*error)
        sections = []
        for item in response["sections"]:
            if obs := item.pop("ocr_observation"):
                result = obs["result"]
                result["scores"] = tuple(result["scores"])
                obs = OCRObservation(obs["category"], OCRResult(**result))
            sections.append(ExtractedSection(**item, ocr_observation=obs))
        return sections
    except (OSError, subprocess.SubprocessError, TypeError, IndexError, KeyError, ValueError):
        raise _unavailable() from None
