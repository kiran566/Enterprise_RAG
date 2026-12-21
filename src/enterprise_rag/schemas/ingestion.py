"""Pydantic v2 data contracts for Stage 1 document ingestion."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field

from enterprise_rag.schemas.common import DocumentType, IngestionStatus


class RawDocumentInput(BaseModel):
    """Contract passed into the ingestion pipeline for a single file."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    file_bytes: bytes = Field(description="Raw binary contents of the document.")
    filename: str = Field(min_length=1, description="Original filename including extension.")
    mime_type: str | None = Field(default=None, description="Optional MIME type hint.")
    content_hash: str | None = Field(
        default=None,
        description="Optional precomputed SHA-256 hex digest of `file_bytes`.",
    )
    uploaded_by: str | None = Field(default=None, description="Uploader identity if known.")
    source_path: str | None = Field(default=None, description="Original filesystem path if local.")


class ExtractedTable(BaseModel):
    """Structured table extracted from a document page."""

    table_index: int = Field(ge=0)
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    markdown: str = Field(default="", description="Markdown rendering of the table for LLM/chunker use.")


class ParsedPage(BaseModel):
    """Normalized content extracted from a single page (or logical section for DOCX/TXT)."""

    page_num: int = Field(ge=1, description="1-based page number.")
    text: str = Field(default="", description="Cleaned, normalized page text.")
    raw_text: str | None = Field(
        default=None,
        description="Pre-cleaning extracted text kept for debugging if requested.",
    )
    tables: list[ExtractedTable] = Field(default_factory=list)
    image_count: int = Field(default=0, ge=0)
    ocr_used: bool = Field(default=False)
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Mean OCR confidence in [0.0, 1.0] when OCR was executed.",
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    @computed_field
    @property
    def char_count(self) -> int:
        return len(self.text)


class ParsedDocument(BaseModel):
    """Output contract produced by Stage 1 Ingestion and consumed by Stage 2/3."""

    document_id: str = Field(description="Deterministic UUID derived from `content_hash`.")
    filename: str
    source_path: str | None = None
    mime_type: str
    doc_type: DocumentType
    content_hash: str = Field(min_length=64, max_length=64, description="SHA-256 hex digest.")
    file_size_bytes: int = Field(ge=0)
    page_count: int = Field(ge=0)
    raw_pages: list[ParsedPage] = Field(default_factory=list)
    full_text: str = Field(default="", description="Cleaned full document text joined across pages.")
    ocr_used: bool = Field(default=False)
    parser_name: str
    source_metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Native file properties (e.g., PDF author/title, DOCX core properties).",
    )
    warnings: list[str] = Field(default_factory=list)
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    uploaded_by: str | None = None

    @computed_field
    @property
    def total_chars(self) -> int:
        return len(self.full_text)

    @computed_field
    @property
    def table_count(self) -> int:
        return sum(len(page.tables) for page in self.raw_pages)


class IngestionResult(BaseModel):
    """Result envelope returned for every document processed by `IngestionPipeline`."""

    status: IngestionStatus
    document_id: str | None = None
    content_hash: str | None = None
    filename: str
    document: ParsedDocument | None = None
    duplicate_of: str | None = None
    error: str | None = None
    elapsed_ms: float = Field(default=0.0, ge=0.0)
    output_path: str | None = None
