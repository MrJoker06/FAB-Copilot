from __future__ import annotations

from dataclasses import dataclass

from .ocr_quality import OCRObservation


class DocumentError(Exception):
    def __init__(self, status_code: int, error_code: str, detail: str, retryable: bool = False):
        super().__init__(detail)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail
        self.retryable = retryable


@dataclass(frozen=True)
class ExtractedSection:
    page_number: int | None
    section_path: str
    content: str
    ocr_observation: OCRObservation | None = None
