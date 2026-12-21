"""Base parser interface and shared table formatting helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from enterprise_rag.schemas.ingestion import ExtractedTable, ParsedPage, RawDocumentInput


class BaseParser(ABC):
    """Abstract base class implemented by all document format parsers."""

    name: str = "base"
    supported_extensions: frozenset[str] = frozenset()

    @abstractmethod
    def parse(self, raw: RawDocumentInput) -> tuple[list[ParsedPage], dict[str, Any], list[str]]:
        """Parse `raw` into `(pages, source_metadata, warnings)`."""


def rows_to_table(table_index: int, raw_rows: list[list[str | None]]) -> ExtractedTable | None:
    """Convert extracted cell rows into a normalized `ExtractedTable` with Markdown."""
    cleaned_rows: list[list[str]] = []
    for row in raw_rows:
        cells = [" ".join((cell or "").split()).replace("|", r"\|") for cell in row]
        if any(cells):
            cleaned_rows.append(cells)

    if not cleaned_rows:
        return None

    width = max(len(row) for row in cleaned_rows)
    padded = [row + [""] * (width - len(row)) for row in cleaned_rows]

    headers = padded[0]
    body_rows = padded[1:]

    header_line = "| " + " | ".join(headers) + " |"
    separator_line = "| " + " | ".join("---" for _ in range(width)) + " |"
    body_lines = ["| " + " | ".join(row) + " |" for row in body_rows]
    markdown = "\n".join([header_line, separator_line, *body_lines])

    return ExtractedTable(
        table_index=table_index,
        headers=headers,
        rows=body_rows,
        markdown=markdown,
    )
