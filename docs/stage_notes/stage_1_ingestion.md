# Stage 1 Notes — Document Ingestion & Parsing

## What Was Built
- **`core/`**
  - `config.py`: `Settings` (`pydantic-settings`) loading `.env`, ignoring unknown future-stage keys.
  - `logging.py`: structured logging via `structlog` (console dev mode or JSON mode).
  - `exceptions.py`: explicit exception hierarchy (`FileValidationError`, `UnsupportedFileTypeError`, `DocumentParsingError`, `OCRUnavailableError`, `OCRError`).
- **`schemas/`**
  - `common.py`: `IngestionStatus` and `DocumentType` enums.
  - `ingestion.py`: `RawDocumentInput`, `ExtractedTable`, `ParsedPage`, `ParsedDocument`, `IngestionResult`.
- **`ingestion/`**
  - `dedup.py`: SHA-256 hashing (bytes + streaming file), deterministic UUID5 `document_id`, `DocumentRegistry` protocol, `InMemoryDocumentRegistry`, and atomic `JsonManifestRegistry` (swappable for PostgreSQL in Stage 2).
  - `cleaning.py`: Unicode NFKC normalization, invisible/control char stripping, hyphenated line-break repair, whitespace normalization, and multi-page repeating header/footer detection (normalizes digits so `Page 1 of N` matches).
  - `ocr.py`: `TesseractOCR` wrapper with Pillow grayscale + autocontrast preprocessing and mean word confidence scoring. Gracefully degrades with a warning when the Tesseract binary is not installed.
  - `parsers/`:
    - `TextParser` (`.txt`, `.md`, `.markdown`) with UTF-8/BOM and `latin-1` fallback.
    - `DocxParser` (`.docx`) preserving exact paragraph/table reading order via XML body iteration, Markdown heading/bullet hints, table extraction, and core properties.
    - `PdfParser` (`.pdf`) via PyMuPDF (`pymupdf`) with encrypted-PDF rejection, metadata extraction, table extraction (`find_tables()`), scanned-page heuristic (`is_page_scanned`), and OCR fallback.
  - `pipeline.py`: `IngestionPipeline` orchestrating validation → SHA-256 dedup → parse/OCR → clean/strip headers → JSON persistence to `data/processed/`.
- **`scripts/run_ingestion.py`**: CLI runner for single files or directories.

## Key Design Decisions
1. **Deterministic IDs (`uuid5` of SHA-256):** Re-ingesting identical bytes always maps to the same `document_id`, keeping Stage 2/4 idempotent.
2. **Reading order in DOCX:** Iterating `doc.element.body.iterchildren()` prevents all tables from being lumped at the end of the document.
3. **Graceful OCR fallback:** Scanned PDFs trigger Tesseract when available; if Tesseract isn't installed on the machine yet, the pipeline records a warning instead of crashing the batch.
4. **Lightweight deps first:** Kept Docling out of Stage 1 so installs stay fast and laptop-friendly; the `BaseParser` interface allows adding a `DoclingParser` later without touching the pipeline.

## Quick Usage
```powershell
.venv\Scripts\activate
python scripts/run_ingestion.py data/raw
pytest
```
