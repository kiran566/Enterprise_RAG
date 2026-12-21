"""Common enums and shared value types used across pipeline stages."""

from __future__ import annotations

from enum import StrEnum


class IngestionStatus(StrEnum):
    """Lifecycle status of a document through ingestion and indexing."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    PARSED = "PARSED"
    SKIPPED_DUPLICATE = "SKIPPED_DUPLICATE"
    INDEXED = "INDEXED"
    FAILED = "FAILED"


class DocumentType(StrEnum):
    """Supported normalized document types for Stage 1 ingestion."""

    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    MARKDOWN = "markdown"
    UNKNOWN = "unknown"
