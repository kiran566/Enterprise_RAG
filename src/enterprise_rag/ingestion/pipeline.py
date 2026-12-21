"""End-to-end Stage 1 document ingestion orchestrator."""

from __future__ import annotations

import mimetypes
import time
from collections.abc import Sequence
from pathlib import Path

from enterprise_rag.core.config import Settings, get_settings
from enterprise_rag.core.exceptions import (
    FileValidationError,
    IngestionError,
    UnsupportedFileTypeError,
)
from enterprise_rag.core.logging import get_logger
from enterprise_rag.ingestion.cleaning import clean_text, strip_headers_footers
from enterprise_rag.ingestion.dedup import (
    DocumentRegistry,
    JsonManifestRegistry,
    compute_sha256,
    deterministic_document_id,
)
from enterprise_rag.ingestion.ocr import TesseractOCR
from enterprise_rag.ingestion.parsers import BaseParser, DocxParser, PdfParser, TextParser
from enterprise_rag.schemas.common import DocumentType, IngestionStatus
from enterprise_rag.schemas.ingestion import IngestionResult, ParsedDocument, RawDocumentInput

logger = get_logger(__name__)

_EXTENSION_TO_DOC_TYPE: dict[str, DocumentType] = {
    ".pdf": DocumentType.PDF,
    ".docx": DocumentType.DOCX,
    ".txt": DocumentType.TXT,
    ".md": DocumentType.MARKDOWN,
    ".markdown": DocumentType.MARKDOWN,
}

_EXTENSION_TO_MIME: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}


def detect_doc_type(filename: str) -> DocumentType:
    """Map a filename extension to a normalized `DocumentType`."""
    ext = Path(filename).suffix.lower()
    return _EXTENSION_TO_DOC_TYPE.get(ext, DocumentType.UNKNOWN)


def detect_mime_type(filename: str, fallback: str | None = None) -> str:
    """Resolve MIME type using explicit overrides, stdlib mimetypes, then fallback."""
    ext = Path(filename).suffix.lower()
    if ext in _EXTENSION_TO_MIME:
        return _EXTENSION_TO_MIME[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or fallback or "application/octet-stream"


def build_default_parsers(settings: Settings) -> list[BaseParser]:
    """Construct the default Stage 1 parser suite from settings."""
    ocr_engine = TesseractOCR(
        tesseract_cmd=settings.tesseract_cmd,
        default_lang=settings.ocr_language,
    )
    return [
        PdfParser(
            ocr_engine=ocr_engine,
            ocr_enabled=settings.ocr_enabled,
            ocr_dpi=settings.ocr_dpi,
            ocr_min_text_chars=settings.ocr_min_text_chars,
            ocr_min_alpha_ratio=settings.ocr_min_alpha_ratio,
        ),
        DocxParser(),
        TextParser(),
    ]


class IngestionPipeline:
    """Orchestrates validation, deduplication, parsing, OCR, cleaning, and persistence."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        registry: DocumentRegistry | None = None,
        parsers: Sequence[BaseParser] | None = None,
        output_dir: Path | None = None,
        save_processed: bool = True,
    ) -> None:
        self.settings = settings or get_settings()
        self.registry: DocumentRegistry = registry or JsonManifestRegistry(
            self.settings.ingestion_manifest_path
        )
        self.output_dir = Path(output_dir) if output_dir else self.settings.processed_data_dir
        self.save_processed = save_processed

        self._parsers: dict[str, BaseParser] = {}
        for parser in parsers if parsers is not None else build_default_parsers(self.settings):
            self.register_parser(parser)

    @property
    def supported_extensions(self) -> frozenset[str]:
        return frozenset(self._parsers.keys())

    def register_parser(self, parser: BaseParser) -> None:
        """Register a parser for all of its supported lowercase extensions."""
        for ext in parser.supported_extensions:
            self._parsers[ext.lower()] = parser

    def _validate_input(self, raw: RawDocumentInput) -> BaseParser:
        if not raw.file_bytes:
            raise FileValidationError(f"File '{raw.filename}' is empty (0 bytes).")

        max_bytes = int(self.settings.max_file_size_mb * 1024 * 1024)
        if len(raw.file_bytes) > max_bytes:
            raise FileValidationError(
                f"File '{raw.filename}' ({len(raw.file_bytes)} bytes) exceeds max size "
                f"of {self.settings.max_file_size_mb:.1f} MB."
            )

        ext = Path(raw.filename).suffix.lower()
        parser = self._parsers.get(ext)
        if parser is None:
            supported = ", ".join(sorted(self._parsers.keys()))
            raise UnsupportedFileTypeError(
                f"Unsupported file extension '{ext or '(none)'}' for '{raw.filename}'. "
                f"Supported: {supported}."
            )
        return parser

    def _persist_document(self, document: ParsedDocument) -> Path:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.output_dir / f"{document.document_id}.json"
        out_path.write_text(document.model_dump_json(indent=2), encoding="utf-8")
        return out_path

    def ingest_bytes(self, raw: RawDocumentInput, *, force: bool = False) -> IngestionResult:
        """Ingest raw document bytes and return an `IngestionResult`."""
        start = time.perf_counter()

        try:
            parser = self._validate_input(raw)
        except IngestionError as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.warning("ingestion.validation_failed", filename=raw.filename, error=str(exc))
            return IngestionResult(
                status=IngestionStatus.FAILED,
                filename=raw.filename,
                error=str(exc),
                elapsed_ms=round(elapsed_ms, 2),
            )

        content_hash = raw.content_hash or compute_sha256(raw.file_bytes)
        document_id = deterministic_document_id(content_hash)

        if not force:
            existing_id = self.registry.get_by_hash(content_hash)
            if existing_id is not None:
                elapsed_ms = (time.perf_counter() - start) * 1000
                logger.info(
                    "ingestion.skipped_duplicate",
                    filename=raw.filename,
                    content_hash=content_hash[:12],
                    existing_document_id=existing_id,
                )
                return IngestionResult(
                    status=IngestionStatus.SKIPPED_DUPLICATE,
                    document_id=existing_id,
                    duplicate_of=existing_id,
                    content_hash=content_hash,
                    filename=raw.filename,
                    elapsed_ms=round(elapsed_ms, 2),
                )

        try:
            pages, source_metadata, warnings = parser.parse(raw)

            # Clean each page individually first so header/footer matching sees normalized lines.
            cleaned_texts = [clean_text(page.text) for page in pages]

            if self.settings.strip_headers_footers and len(cleaned_texts) >= self.settings.header_footer_min_pages:
                cleaned_texts, removed_lines = strip_headers_footers(
                    cleaned_texts,
                    min_pages=self.settings.header_footer_min_pages,
                    threshold=self.settings.header_footer_threshold,
                    edge_lines=self.settings.header_footer_edge_lines,
                )
                if removed_lines > 0:
                    warnings.append(
                        f"Stripped {removed_lines} repeating header/footer line(s) across pages."
                    )

            for page, cleaned in zip(pages, cleaned_texts, strict=True):
                page.text = cleaned

            full_text = "\n\n".join(page.text for page in pages if page.text).strip()
            ocr_used = any(page.ocr_used for page in pages)

            document = ParsedDocument(
                document_id=document_id,
                filename=raw.filename,
                source_path=raw.source_path,
                mime_type=detect_mime_type(raw.filename, fallback=raw.mime_type),
                doc_type=detect_doc_type(raw.filename),
                content_hash=content_hash,
                file_size_bytes=len(raw.file_bytes),
                page_count=len(pages),
                raw_pages=pages,
                full_text=full_text,
                ocr_used=ocr_used,
                parser_name=parser.name,
                source_metadata=source_metadata,
                warnings=warnings,
                uploaded_by=raw.uploaded_by,
            )

            output_path: str | None = None
            if self.save_processed:
                output_path = str(self._persist_document(document))

            self.registry.register(content_hash, document_id, raw.filename)
            elapsed_ms = (time.perf_counter() - start) * 1000

            logger.info(
                "ingestion.parsed",
                filename=raw.filename,
                document_id=document_id,
                parser=parser.name,
                pages=document.page_count,
                chars=document.total_chars,
                tables=document.table_count,
                ocr_used=document.ocr_used,
                elapsed_ms=round(elapsed_ms, 2),
            )

            return IngestionResult(
                status=IngestionStatus.PARSED,
                document_id=document_id,
                content_hash=content_hash,
                filename=raw.filename,
                document=document,
                elapsed_ms=round(elapsed_ms, 2),
                output_path=output_path,
            )

        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.exception("ingestion.failed", filename=raw.filename, error=str(exc))
            return IngestionResult(
                status=IngestionStatus.FAILED,
                document_id=document_id,
                content_hash=content_hash,
                filename=raw.filename,
                error=str(exc),
                elapsed_ms=round(elapsed_ms, 2),
            )

    def ingest_file(
        self,
        path: Path | str,
        *,
        uploaded_by: str | None = None,
        force: bool = False,
    ) -> IngestionResult:
        """Read a local file from disk and run it through the ingestion pipeline."""
        file_path = Path(path)
        if not file_path.exists() or not file_path.is_file():
            return IngestionResult(
                status=IngestionStatus.FAILED,
                filename=file_path.name,
                error=f"File not found: {file_path}",
            )

        file_bytes = file_path.read_bytes()
        raw = RawDocumentInput(
            file_bytes=file_bytes,
            filename=file_path.name,
            mime_type=detect_mime_type(file_path.name),
            uploaded_by=uploaded_by,
            source_path=str(file_path.resolve()),
        )
        return self.ingest_bytes(raw, force=force)

    def ingest_directory(
        self,
        directory: Path | str,
        *,
        recursive: bool = True,
        uploaded_by: str | None = None,
        force: bool = False,
    ) -> list[IngestionResult]:
        """Ingest all supported files inside `directory` in sorted order."""
        dir_path = Path(directory)
        if not dir_path.exists() or not dir_path.is_dir():
            raise FileValidationError(f"Directory not found: {dir_path}")

        iterator = dir_path.rglob("*") if recursive else dir_path.glob("*")
        files = sorted(
            candidate
            for candidate in iterator
            if candidate.is_file() and candidate.suffix.lower() in self.supported_extensions
        )

        logger.info("ingestion.batch_started", directory=str(dir_path), file_count=len(files))
        results = [
            self.ingest_file(file_path, uploaded_by=uploaded_by, force=force)
            for file_path in files
        ]
        return results
