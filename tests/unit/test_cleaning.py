"""Unit tests for text cleaning and repeating header/footer removal."""

from __future__ import annotations

from enterprise_rag.ingestion.cleaning import (
    clean_text,
    detect_repeating_headers_footers,
    fix_hyphenated_line_breaks,
    normalize_unicode,
    normalize_whitespace,
    strip_headers_footers,
)


def test_normalize_unicode_and_invisible_chars() -> None:
    raw = "“Smart” \u2014 dash\u00adword\u200b\x00\u00a0end\ufeff"
    cleaned = normalize_unicode(raw)

    assert cleaned == '"Smart" - dashword end'


def test_fix_hyphenated_line_breaks() -> None:
    raw = "We build enter-\nprise retrie-\nval pipelines with well-known tools."
    assert (
        fix_hyphenated_line_breaks(raw)
        == "We build enterprise retrieval pipelines with well-known tools."
    )


def test_normalize_whitespace() -> None:
    raw = "Line   one\t\twith spaces  \r\n\r\n\r\n\r\nLine two   "
    assert normalize_whitespace(raw) == "Line one with spaces\n\nLine two"


def test_clean_text_end_to_end() -> None:
    raw = "  \ufeff“Docu-\nment”\t\tTitle  \r\n\r\n\r\nBody\x07 text.  "
    assert clean_text(raw) == '"Document" Title\n\nBody text.'


def test_strip_repeating_headers_footers_with_dynamic_page_numbers() -> None:
    pages = [
        "Acme Corp Confidential\nQuarterly revenue grew by 12%.\nPage 1 of 4",
        "Acme Corp Confidential\nOperating margin improved slightly.\nPage 2 of 4",
        "Acme Corp Confidential\nCash reserves stayed strong.\nPage 3 of 4",
        "Acme Corp Confidential\nGuidance remains positive.\nPage 4 of 4",
    ]

    headers, footers = detect_repeating_headers_footers(pages)
    assert "acme corp confidential" in headers
    assert "page # of #" in footers

    cleaned, removed = strip_headers_footers(pages)
    assert removed == 8
    assert all("Acme Corp Confidential" not in p for p in cleaned)
    assert all("Page " not in p for p in cleaned)
    assert cleaned[0] == "Quarterly revenue grew by 12%."


def test_strip_headers_footers_skips_short_docs() -> None:
    pages = ["Shared Header\nBody A", "Shared Header\nBody B"]
    cleaned, removed = strip_headers_footers(pages, min_pages=3)
    assert removed == 0
    assert cleaned == pages
