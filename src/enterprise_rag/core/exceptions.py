"""Custom exception hierarchy for Enterprise RAG."""

from __future__ import annotations


class EnterpriseRAGError(Exception):
    """Base exception for all application errors."""


class IngestionError(EnterpriseRAGError):
    """Base exception for Stage 1 document ingestion failures."""


class FileValidationError(IngestionError):
    """Raised when an input file fails size, emptiness, or path checks."""


class UnsupportedFileTypeError(IngestionError):
    """Raised when no registered parser supports the file extension or MIME type."""


class DocumentParsingError(IngestionError):
    """Raised when a parser fails to read or extract content from a document."""


class OCRUnavailableError(IngestionError):
    """Raised when OCR is required but the Tesseract binary is not available."""


class OCRError(IngestionError):
    """Raised when OCR execution fails on a page or image."""


class DuplicateDocumentError(IngestionError):
    """Raised when strict deduplication rejects an already-ingested document."""
