"""CLI runner for Stage 1 document ingestion.

Examples:
    python scripts/run_ingestion.py data/raw
    python scripts/run_ingestion.py data/raw/policy.pdf --force
    python scripts/run_ingestion.py data/raw --no-ocr --json-logs
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from enterprise_rag.core.config import get_settings
from enterprise_rag.core.logging import configure_logging
from enterprise_rag.ingestion.pipeline import IngestionPipeline
from enterprise_rag.schemas.common import IngestionStatus


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Stage 1 document ingestion on a file or directory.",
    )
    parser.add_argument(
        "target",
        type=Path,
        nargs="?",
        default=None,
        help="File or directory to ingest (defaults to RAW_DATA_DIR from settings).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for parsed JSON outputs (defaults to PROCESSED_DATA_DIR).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-ingest files even if their SHA-256 hash already exists in the manifest.",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Do not recurse into subdirectories when target is a directory.",
    )
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="Disable Tesseract OCR fallback for scanned PDF pages.",
    )
    parser.add_argument(
        "--no-strip-headers",
        action="store_true",
        help="Disable repeating header/footer removal.",
    )
    parser.add_argument(
        "--uploaded-by",
        type=str,
        default=None,
        help="Optional uploader identifier recorded on parsed documents.",
    )
    parser.add_argument(
        "--json-logs",
        action="store_true",
        help="Emit structured JSON logs instead of console logs.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = get_settings()

    if args.no_ocr:
        settings = settings.model_copy(update={"ocr_enabled": False})
    if args.no_strip_headers:
        settings = settings.model_copy(update={"strip_headers_footers": False})

    configure_logging(level=settings.log_level, json_logs=args.json_logs)

    target = args.target or settings.raw_data_dir
    if not target.exists():
        print(f"Error: target path does not exist: {target}", file=sys.stderr)
        return 1

    pipeline = IngestionPipeline(settings=settings, output_dir=args.output_dir)

    if target.is_file():
        results = [
            pipeline.ingest_file(target, uploaded_by=args.uploaded_by, force=args.force)
        ]
    else:
        results = pipeline.ingest_directory(
            target,
            recursive=not args.no_recursive,
            uploaded_by=args.uploaded_by,
            force=args.force,
        )

    if not results:
        print(
            f"No supported files found in '{target}'. "
            f"Supported extensions: {', '.join(sorted(pipeline.supported_extensions))}"
        )
        return 0

    parsed = [r for r in results if r.status == IngestionStatus.PARSED]
    skipped = [r for r in results if r.status == IngestionStatus.SKIPPED_DUPLICATE]
    failed = [r for r in results if r.status == IngestionStatus.FAILED]

    print("\n=== Ingestion Summary ===")
    print(f"Total: {len(results)} | Parsed: {len(parsed)} | Skipped (dup): {len(skipped)} | Failed: {len(failed)}")
    for result in results:
        extra = ""
        if result.status == IngestionStatus.PARSED and result.document:
            extra = (
                f"pages={result.document.page_count} "
                f"chars={result.document.total_chars} "
                f"tables={result.document.table_count} "
                f"ocr={result.document.ocr_used}"
            )
            if result.document.warnings:
                extra += f" warnings={len(result.document.warnings)}"
        elif result.status == IngestionStatus.SKIPPED_DUPLICATE:
            extra = f"duplicate_of={result.duplicate_of}"
        elif result.status == IngestionStatus.FAILED:
            extra = f"error={result.error}"
        print(f"  [{result.status.value:17s}] {result.filename} ({result.elapsed_ms:.1f} ms) {extra}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
