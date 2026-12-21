"""DOCX document parser preserving paragraph and table reading order."""

from __future__ import annotations

import io
from typing import Any

from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from enterprise_rag.core.exceptions import DocumentParsingError
from enterprise_rag.ingestion.parsers.base import BaseParser, rows_to_table
from enterprise_rag.schemas.ingestion import ExtractedTable, ParsedPage, RawDocumentInput


def _format_paragraph(paragraph: Paragraph) -> str:
    """Render DOCX paragraphs with lightweight Markdown heading markers."""
    text = paragraph.text.strip()
    if not text:
        return ""

    style_name = (paragraph.style.name or "").strip().lower() if paragraph.style else ""
    if style_name == "title":
        return f"# {text}"
    if style_name.startswith("heading"):
        parts = style_name.split()
        if len(parts) == 2 and parts[1].isdigit():
            level = max(1, min(6, int(parts[1])))
            return f"{'#' * level} {text}"
    if "list bullet" in style_name:
        return f"- {text}"
    return text


def _extract_core_metadata(doc: DocxDocument) -> dict[str, Any]:
    props = doc.core_properties
    raw_meta: dict[str, Any] = {
        "title": props.title,
        "author": props.author,
        "subject": props.subject,
        "keywords": props.keywords,
        "category": props.category,
        "comments": props.comments,
        "created": props.created.isoformat() if props.created else None,
        "modified": props.modified.isoformat() if props.modified else None,
        "last_modified_by": props.last_modified_by,
    }
    return {k: v for k, v in raw_meta.items() if v}


class DocxParser(BaseParser):
    """Parser for `.docx` files using `python-docx`.

    Iterates XML body children directly so paragraphs and tables keep their
    exact reading order (rather than grouping all tables at the end).
    """

    name = "python-docx"
    supported_extensions = frozenset({".docx"})

    def parse(self, raw: RawDocumentInput) -> tuple[list[ParsedPage], dict[str, Any], list[str]]:
        try:
            doc = DocxDocument(io.BytesIO(raw.file_bytes))
        except Exception as exc:
            raise DocumentParsingError(f"Failed to open DOCX '{raw.filename}': {exc}") from exc

        blocks: list[str] = []
        tables: list[ExtractedTable] = []
        warnings: list[str] = []

        for child in doc.element.body.iterchildren():
            if isinstance(child, CT_P):
                paragraph_text = _format_paragraph(Paragraph(child, doc))
                if paragraph_text:
                    blocks.append(paragraph_text)
            elif isinstance(child, CT_Tbl):
                table = Table(child, doc)
                raw_rows = [[cell.text for cell in row.cells] for row in table.rows]
                extracted = rows_to_table(len(tables), raw_rows)
                if extracted is not None:
                    tables.append(extracted)
                    blocks.append(extracted.markdown)

        full_text = "\n\n".join(blocks)
        if not full_text.strip():
            warnings.append(f"No extractable text found in DOCX '{raw.filename}'.")

        source_metadata = _extract_core_metadata(doc)
        page = ParsedPage(
            page_num=1,
            text=full_text,
            raw_text=full_text,
            tables=tables,
            metadata={"block_count": len(blocks)},
        )
        return [page], source_metadata, warnings
