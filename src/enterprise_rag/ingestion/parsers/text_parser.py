"""Plain-text and Markdown document parser."""

from __future__ import annotations

from typing import Any

from enterprise_rag.ingestion.parsers.base import BaseParser
from enterprise_rag.schemas.ingestion import ParsedPage, RawDocumentInput


class TextParser(BaseParser):
    """Parser for `.txt`, `.md`, and `.markdown` files with encoding fallback."""

    name = "text"
    supported_extensions = frozenset({".txt", ".md", ".markdown"})

    def parse(self, raw: RawDocumentInput) -> tuple[list[ParsedPage], dict[str, Any], list[str]]:
        warnings: list[str] = []
        encoding_used = "utf-8"

        try:
            text = raw.file_bytes.decode("utf-8-sig")
            encoding_used = "utf-8"
        except UnicodeDecodeError:
            text = raw.file_bytes.decode("latin-1")
            encoding_used = "latin-1"
            warnings.append(
                f"File '{raw.filename}' was not valid UTF-8; decoded using latin-1 fallback."
            )

        page = ParsedPage(
            page_num=1,
            text=text,
            raw_text=text,
            metadata={"encoding": encoding_used},
        )
        source_metadata: dict[str, Any] = {"encoding": encoding_used}
        return [page], source_metadata, warnings
