"""Unit tests for Stage 1 TXT, DOCX, and PDF parsers."""

from __future__ import annotations

import io
from dataclasses import dataclass

import pymupdf
import pytest
from docx import Document as DocxDocument

from enterprise_rag.core.exceptions import DocumentParsingError
from enterprise_rag.ingestion.ocr import OCRResult
from enterprise_rag.ingestion.parsers import (
    DocxParser,
    PdfParser,
    TextParser,
    is_page_scanned,
    rows_to_table,
)
from enterprise_rag.schemas.ingestion import RawDocumentInput


def _make_pdf_bytes(
    pages: list[str],
    *,
    metadata: dict[str, str] | None = None,
    password: str | None = None,
) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=12)
    if metadata:
        doc.set_metadata(metadata)
    if password:
        data = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=password,
            user_pw=password,
        )
    else:
        data = doc.tobytes()
    doc.close()
    return data


def _make_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.core_properties.title = "Engineering Handbook"
    doc.core_properties.author = "Platform Team"

    doc.add_heading("Overview", level=1)
    doc.add_paragraph("First paragraph before the table.")

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Target"
    table.cell(1, 0).text = "P95 Latency"
    table.cell(1, 1).text = "< 3s"

    doc.add_paragraph("Final paragraph after the table.")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@dataclass
class FakeOCR:
    available: bool = True
    returned_text: str = "Recovered scanned text from OCR engine with enough length."
    confidence: float = 0.91
    calls: int = 0

    def is_available(self) -> bool:
        return self.available

    def extract_text(self, image_bytes: bytes, *, lang: str | None = None) -> OCRResult:
        self.calls += 1
        assert image_bytes.startswith(b"\x89PNG")
        return OCRResult(text=self.returned_text, confidence=self.confidence)


def test_rows_to_table_formats_markdown_and_escapes_pipes() -> None:
    table = rows_to_table(
        0,
        [
            ["Name", "Notes"],
            ["Alpha | Beta", "Line 1\nLine 2"],
            [None, ""],
        ],
    )
    assert table is not None
    assert table.headers == ["Name", "Notes"]
    assert table.rows == [[r"Alpha \| Beta", "Line 1 Line 2"]]
    assert "| Alpha \\| Beta | Line 1 Line 2 |" in table.markdown


def test_text_parser_utf8_and_latin1_fallback() -> None:
    parser = TextParser()

    utf8_raw = RawDocumentInput(file_bytes="\ufeffHello UTF-8".encode(), filename="note.txt")
    pages, meta, warnings = parser.parse(utf8_raw)
    assert pages[0].text == "Hello UTF-8"
    assert meta["encoding"] == "utf-8"
    assert warnings == []

    latin1_raw = RawDocumentInput(file_bytes="Café report".encode("latin-1"), filename="legacy.txt")
    pages, meta, warnings = parser.parse(latin1_raw)
    assert pages[0].text == "Café report"
    assert meta["encoding"] == "latin-1"
    assert len(warnings) == 1


def test_docx_parser_preserves_reading_order_and_tables() -> None:
    parser = DocxParser()
    raw = RawDocumentInput(file_bytes=_make_docx_bytes(), filename="handbook.docx")

    pages, meta, warnings = parser.parse(raw)
    assert len(pages) == 1
    assert warnings == []
    assert meta["title"] == "Engineering Handbook"
    assert meta["author"] == "Platform Team"
    assert len(pages[0].tables) == 1

    text = pages[0].text
    assert "# Overview" in text
    assert text.index("First paragraph") < text.index("| Metric | Target |") < text.index("Final paragraph")


def test_is_page_scanned_heuristics() -> None:
    assert is_page_scanned("", image_count=1) is True
    assert is_page_scanned("Page 1", image_count=0, min_text_chars=40) is True
    assert is_page_scanned("12345 67890 ### $$$ %%%% &&&& **** ++++ 99999 00000", image_count=1) is True
    assert is_page_scanned("This is a normal digital PDF page with plenty of readable words.", image_count=0) is False


def test_pdf_parser_digital_text_and_metadata() -> None:
    pdf_bytes = _make_pdf_bytes(
        [
            "Page one contains enough digital text so OCR will never be triggered here.",
            "Page two also contains plenty of clean digital text for direct extraction.",
        ],
        metadata={"title": "RAG Design", "author": "Kiran"},
    )
    fake_ocr = FakeOCR()
    parser = PdfParser(ocr_engine=fake_ocr, ocr_enabled=True)  # type: ignore[arg-type]

    pages, meta, warnings = parser.parse(RawDocumentInput(file_bytes=pdf_bytes, filename="design.pdf"))
    assert len(pages) == 2
    assert meta["title"] == "RAG Design"
    assert meta["author"] == "Kiran"
    assert warnings == []
    assert fake_ocr.calls == 0
    assert "Page one contains enough digital text" in pages[0].text


def test_pdf_parser_invokes_ocr_on_scanned_page() -> None:
    pdf_bytes = _make_pdf_bytes([""])
    fake_ocr = FakeOCR()
    parser = PdfParser(ocr_engine=fake_ocr, ocr_enabled=True)  # type: ignore[arg-type]

    pages, _, warnings = parser.parse(RawDocumentInput(file_bytes=pdf_bytes, filename="scan.pdf"))
    assert fake_ocr.calls == 1
    assert pages[0].ocr_used is True
    assert pages[0].confidence == 0.91
    assert pages[0].text == fake_ocr.returned_text
    assert warnings == []


def test_pdf_parser_warns_gracefully_when_tesseract_unavailable() -> None:
    pdf_bytes = _make_pdf_bytes([""])
    fake_ocr = FakeOCR(available=False)
    parser = PdfParser(ocr_engine=fake_ocr, ocr_enabled=True)  # type: ignore[arg-type]

    pages, _, warnings = parser.parse(RawDocumentInput(file_bytes=pdf_bytes, filename="scan.pdf"))
    assert pages[0].ocr_used is False
    assert any("Tesseract OCR is not installed" in w for w in warnings)


def test_pdf_parser_rejects_encrypted_pdf() -> None:
    pdf_bytes = _make_pdf_bytes(["Secret content here with enough text."], password="secret")
    parser = PdfParser(ocr_enabled=False)

    with pytest.raises(DocumentParsingError, match="encrypted"):
        parser.parse(RawDocumentInput(file_bytes=pdf_bytes, filename="locked.pdf"))
