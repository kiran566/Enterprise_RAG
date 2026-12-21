"""Stage 1: File parsing, scanned-PDF detection, OCR, cleaning, and deduplication."""

from enterprise_rag.ingestion.cleaning import (
    clean_text,
    detect_repeating_headers_footers,
    fix_hyphenated_line_breaks,
    normalize_unicode,
    normalize_whitespace,
    strip_headers_footers,
)
from enterprise_rag.ingestion.dedup import (
    DocumentRegistry,
    InMemoryDocumentRegistry,
    JsonManifestRegistry,
    compute_sha256,
    compute_sha256_file,
    deterministic_document_id,
)
from enterprise_rag.ingestion.ocr import OCRResult, TesseractOCR, resolve_tesseract_cmd
from enterprise_rag.ingestion.parsers import (
    BaseParser,
    DocxParser,
    PdfParser,
    TextParser,
    is_page_scanned,
)
from enterprise_rag.ingestion.pipeline import (
    IngestionPipeline,
    build_default_parsers,
    detect_doc_type,
    detect_mime_type,
)

__all__ = [
    "BaseParser",
    "DocumentRegistry",
    "DocxParser",
    "InMemoryDocumentRegistry",
    "IngestionPipeline",
    "JsonManifestRegistry",
    "OCRResult",
    "PdfParser",
    "TesseractOCR",
    "TextParser",
    "build_default_parsers",
    "clean_text",
    "compute_sha256",
    "compute_sha256_file",
    "detect_doc_type",
    "detect_mime_type",
    "detect_repeating_headers_footers",
    "deterministic_document_id",
    "fix_hyphenated_line_breaks",
    "is_page_scanned",
    "normalize_unicode",
    "normalize_whitespace",
    "resolve_tesseract_cmd",
    "strip_headers_footers",
]
