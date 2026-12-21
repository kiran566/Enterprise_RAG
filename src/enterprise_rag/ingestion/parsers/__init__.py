"""Format-specific document parsers for Stage 1 ingestion."""

from enterprise_rag.ingestion.parsers.base import BaseParser, rows_to_table
from enterprise_rag.ingestion.parsers.docx_parser import DocxParser
from enterprise_rag.ingestion.parsers.pdf_parser import PdfParser, is_page_scanned
from enterprise_rag.ingestion.parsers.text_parser import TextParser

__all__ = [
    "BaseParser",
    "DocxParser",
    "PdfParser",
    "TextParser",
    "is_page_scanned",
    "rows_to_table",
]
