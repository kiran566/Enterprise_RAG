"""Unit tests for the end-to-end Stage 1 `IngestionPipeline`."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from enterprise_rag.core.config import Settings
from enterprise_rag.ingestion.dedup import InMemoryDocumentRegistry
from enterprise_rag.ingestion.pipeline import IngestionPipeline
from enterprise_rag.schemas.common import DocumentType, IngestionStatus
from enterprise_rag.schemas.ingestion import ParsedDocument, RawDocumentInput


def _make_multipage_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _make_pipeline(tmp_path: Path, **setting_overrides: object) -> IngestionPipeline:
    settings = Settings(
        processed_data_dir=tmp_path / "processed",
        ingestion_manifest_path=tmp_path / "processed" / "manifest.json",
        ocr_enabled=False,
        **setting_overrides,  # type: ignore[arg-type]
    )
    return IngestionPipeline(
        settings=settings,
        registry=InMemoryDocumentRegistry(),
        output_dir=tmp_path / "processed",
        save_processed=True,
    )


def test_pipeline_ingests_text_and_persists_json(tmp_path: Path) -> None:
    pipeline = _make_pipeline(tmp_path)
    raw = RawDocumentInput(
        file_bytes=b"Hello   world!\r\n\r\n\r\nSecond para-\ngraph here.",
        filename="notes.md",
        uploaded_by="tester",
    )

    result = pipeline.ingest_bytes(raw)
    assert result.status == IngestionStatus.PARSED
    assert result.document is not None
    assert result.document.doc_type == DocumentType.MARKDOWN
    assert result.document.full_text == "Hello world!\n\nSecond paragraph here."
    assert result.output_path is not None

    saved = Path(result.output_path)
    assert saved.exists()
    reloaded = ParsedDocument.model_validate_json(saved.read_text(encoding="utf-8"))
    assert reloaded.document_id == result.document.document_id
    assert reloaded.uploaded_by == "tester"


def test_pipeline_deduplicates_and_supports_force(tmp_path: Path) -> None:
    pipeline = _make_pipeline(tmp_path)
    file_path = tmp_path / "policy.txt"
    file_path.write_text("Leave policy details.", encoding="utf-8")

    first = pipeline.ingest_file(file_path)
    second = pipeline.ingest_file(file_path)
    forced = pipeline.ingest_file(file_path, force=True)

    assert first.status == IngestionStatus.PARSED
    assert second.status == IngestionStatus.SKIPPED_DUPLICATE
    assert second.duplicate_of == first.document_id
    assert forced.status == IngestionStatus.PARSED
    assert forced.document_id == first.document_id


def test_pipeline_strips_repeating_pdf_headers_and_footers(tmp_path: Path) -> None:
    pipeline = _make_pipeline(tmp_path, header_footer_min_pages=3)
    pdf_bytes = _make_multipage_pdf(
        [
            "Internal Confidential\nSection one discusses architecture choices.\nPage 1 of 3",
            "Internal Confidential\nSection two discusses retrieval metrics.\nPage 2 of 3",
            "Internal Confidential\nSection three discusses deployment plans.\nPage 3 of 3",
        ]
    )

    result = pipeline.ingest_bytes(RawDocumentInput(file_bytes=pdf_bytes, filename="report.pdf"))
    assert result.status == IngestionStatus.PARSED
    assert result.document is not None
    assert "Internal Confidential" not in result.document.full_text
    assert "Page 1 of 3" not in result.document.full_text
    assert "Section two discusses retrieval metrics." in result.document.full_text
    assert any("Stripped" in w for w in result.document.warnings)


def test_pipeline_validation_failures(tmp_path: Path) -> None:
    pipeline = _make_pipeline(tmp_path, max_file_size_mb=0.0001)

    empty_res = pipeline.ingest_bytes(RawDocumentInput(file_bytes=b"", filename="empty.txt"))
    assert empty_res.status == IngestionStatus.FAILED
    assert "empty" in (empty_res.error or "").lower()

    bad_ext = pipeline.ingest_bytes(RawDocumentInput(file_bytes=b"abc", filename="archive.zip"))
    assert bad_ext.status == IngestionStatus.FAILED
    assert "Unsupported file extension" in (bad_ext.error or "")

    too_big = pipeline.ingest_bytes(RawDocumentInput(file_bytes=b"x" * 1024, filename="big.txt"))
    assert too_big.status == IngestionStatus.FAILED
    assert "exceeds max size" in (too_big.error or "")


def test_pipeline_ingest_directory_skips_unsupported(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "a.txt").write_text("Alpha doc", encoding="utf-8")
    (raw_dir / "b.md").write_text("# Beta doc", encoding="utf-8")
    (raw_dir / "ignore.png").write_bytes(b"not supported")

    pipeline = _make_pipeline(tmp_path)
    results = pipeline.ingest_directory(raw_dir)

    assert [r.filename for r in results] == ["a.txt", "b.md"]
    assert all(r.status == IngestionStatus.PARSED for r in results)
