"""Layout-aware PDF parser powered by PyMuPDF with scanned-page OCR fallback."""

from __future__ import annotations

from typing import Any

import pymupdf

from enterprise_rag.core.exceptions import DocumentParsingError, OCRError, OCRUnavailableError
from enterprise_rag.ingestion.ocr import TesseractOCR
from enterprise_rag.ingestion.parsers.base import BaseParser, rows_to_table
from enterprise_rag.schemas.ingestion import ExtractedTable, ParsedPage, RawDocumentInput


def is_page_scanned(
    text: str,
    *,
    image_count: int,
    min_text_chars: int = 40,
    min_alpha_ratio: float = 0.4,
) -> bool:
    """Heuristic to detect whether a PDF page needs OCR.

    A page is flagged as scanned when:
    - Extracted text is empty or shorter than `min_text_chars`, OR
    - The page contains embedded images and extracted text is mostly
      non-alphabetic noise/garbled encoding (`alpha_ratio < min_alpha_ratio`).
    """
    stripped = text.strip()
    if len(stripped) < min_text_chars:
        return True

    if image_count > 0:
        non_space = [ch for ch in stripped if not ch.isspace()]
        if non_space:
            alpha_count = sum(1 for ch in non_space if ch.isalpha())
            if (alpha_count / len(non_space)) < min_alpha_ratio:
                return True

    return False


def _extract_pdf_metadata(doc: pymupdf.Document) -> dict[str, Any]:
    raw_meta = doc.metadata or {}
    return {k: v for k, v in raw_meta.items() if v}


def _extract_page_tables(page: pymupdf.Page, page_num: int, warnings: list[str]) -> list[ExtractedTable]:
    tables: list[ExtractedTable] = []
    if not hasattr(page, "find_tables"):
        return tables

    try:
        finder = page.find_tables()
        for raw_table in finder.tables:
            extracted = rows_to_table(len(tables), raw_table.extract())
            if extracted is not None:
                tables.append(extracted)
    except Exception as exc:
        warnings.append(f"Table extraction failed on page {page_num}: {exc}")
    return tables


class PdfParser(BaseParser):
    """Parser for `.pdf` files using PyMuPDF with optional Tesseract OCR fallback."""

    name = "pymupdf"
    supported_extensions = frozenset({".pdf"})

    def __init__(
        self,
        *,
        ocr_engine: TesseractOCR | None = None,
        ocr_enabled: bool = True,
        ocr_dpi: int = 200,
        ocr_min_text_chars: int = 40,
        ocr_min_alpha_ratio: float = 0.4,
    ) -> None:
        self.ocr_engine = ocr_engine or TesseractOCR()
        self.ocr_enabled = ocr_enabled
        self.ocr_dpi = ocr_dpi
        self.ocr_min_text_chars = ocr_min_text_chars
        self.ocr_min_alpha_ratio = ocr_min_alpha_ratio

    def parse(self, raw: RawDocumentInput) -> tuple[list[ParsedPage], dict[str, Any], list[str]]:
        try:
            doc = pymupdf.open(stream=raw.file_bytes, filetype="pdf")
        except Exception as exc:
            raise DocumentParsingError(f"Failed to open PDF '{raw.filename}': {exc}") from exc

        try:
            if doc.is_encrypted and not doc.authenticate(""):
                raise DocumentParsingError(
                    f"PDF '{raw.filename}' is encrypted and cannot be parsed without a password."
                )

            source_metadata = _extract_pdf_metadata(doc)
            warnings: list[str] = []
            pages: list[ParsedPage] = []
            ocr_missing_warned = False

            for page_index in range(len(doc)):
                page_num = page_index + 1
                page = doc[page_index]

                digital_text = page.get_text("text") or ""
                image_count = len(page.get_images(full=True))
                tables = _extract_page_tables(page, page_num, warnings)

                ocr_used = False
                confidence: float | None = None
                chosen_text = digital_text

                needs_ocr = is_page_scanned(
                    digital_text,
                    image_count=image_count,
                    min_text_chars=self.ocr_min_text_chars,
                    min_alpha_ratio=self.ocr_min_alpha_ratio,
                )

                if needs_ocr and self.ocr_enabled:
                    if not self.ocr_engine.is_available():
                        if not ocr_missing_warned:
                            warnings.append(
                                "Scanned/low-text page(s) detected, but Tesseract OCR is not "
                                "installed; falling back to embedded PDF text."
                            )
                            ocr_missing_warned = True
                    else:
                        try:
                            pixmap = page.get_pixmap(dpi=self.ocr_dpi, colorspace=pymupdf.csGRAY)
                            ocr_result = self.ocr_engine.extract_text(pixmap.tobytes("png"))
                            # Prefer OCR text when it yields at least as much useful text
                            if len(ocr_result.text.strip()) >= len(digital_text.strip()):
                                chosen_text = ocr_result.text
                                ocr_used = True
                                confidence = ocr_result.confidence
                        except (OCRUnavailableError, OCRError) as exc:
                            warnings.append(f"OCR failed on page {page_num}: {exc}")
                elif needs_ocr and not self.ocr_enabled:
                    warnings.append(
                        f"Page {page_num} appears scanned/low-text, but OCR is disabled."
                    )

                pages.append(
                    ParsedPage(
                        page_num=page_num,
                        text=chosen_text,
                        raw_text=chosen_text,
                        tables=tables,
                        image_count=image_count,
                        ocr_used=ocr_used,
                        confidence=confidence,
                    )
                )

            return pages, source_metadata, warnings
        finally:
            doc.close()
