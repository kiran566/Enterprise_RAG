"""Text normalization, hyphenation repair, and repeating header/footer removal."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

# Control characters except \t (0x09), \n (0x0A), and \r (0x0D)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Soft hyphens / zero-width characters commonly left behind by PDF generators
_INVISIBLE_CHARS_RE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\ufeff]")
# Broken word hyphenated across a line break: "infor-\nmation" -> "information"
_HYPHEN_LINE_BREAK_RE = re.compile(r"([A-Za-z]{2,})-\s*\n\s*([a-z]{2,})")
# Collapse horizontal runs of spaces/tabs
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t\u00a0]+")
# Collapse 3+ consecutive newlines down to a single blank line
_EXCESS_NEWLINES_RE = re.compile(r"\n{3,}")
# Normalize digits for matching dynamic page numbers like "Page 1 of 12"
_DIGITS_RE = re.compile(r"\d+")

_PUNCTUATION_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00a0": " ",
    }
)


def normalize_unicode(text: str) -> str:
    """Normalize Unicode compatibility forms and strip invisible/control characters."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_PUNCTUATION_TRANSLATION)
    text = _INVISIBLE_CHARS_RE.sub("", text)
    text = _CONTROL_CHARS_RE.sub("", text)
    return text


def fix_hyphenated_line_breaks(text: str) -> str:
    """Rejoin words split across lines with a trailing hyphen."""
    return _HYPHEN_LINE_BREAK_RE.sub(r"\1\2", text)


def normalize_whitespace(text: str) -> str:
    """Standardize line endings, trim line edges, and collapse redundant whitespace."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _EXCESS_NEWLINES_RE.sub("\n\n", text)
    return text.strip()


def clean_text(text: str) -> str:
    """Apply the standard cleaning pipeline to a single page or text block."""
    if not text:
        return ""
    text = normalize_unicode(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = fix_hyphenated_line_breaks(text)
    text = normalize_whitespace(text)
    return text


def _normalize_edge_line(line: str) -> str:
    """Canonicalize a header/footer candidate so dynamic page numbers match."""
    collapsed = _HORIZONTAL_SPACE_RE.sub(" ", line).strip().lower()
    return _DIGITS_RE.sub("#", collapsed)


def _is_edge_candidate(line: str, max_length: int = 120) -> bool:
    stripped = line.strip()
    return bool(stripped) and len(stripped) <= max_length


def detect_repeating_headers_footers(
    pages: list[str],
    *,
    min_pages: int = 3,
    threshold: float = 0.6,
    edge_lines: int = 2,
    max_line_length: int = 120,
) -> tuple[set[str], set[str]]:
    """Identify normalized lines repeating at the top or bottom across pages."""
    if len(pages) < min_pages:
        return set(), set()

    header_counts: Counter[str] = Counter()
    footer_counts: Counter[str] = Counter()

    for page_text in pages:
        non_empty = [line for line in page_text.split("\n") if line.strip()]
        if not non_empty:
            continue

        top_candidates = {
            _normalize_edge_line(line)
            for line in non_empty[:edge_lines]
            if _is_edge_candidate(line, max_line_length)
        }
        bottom_candidates = {
            _normalize_edge_line(line)
            for line in non_empty[-edge_lines:]
            if _is_edge_candidate(line, max_line_length)
        }

        header_counts.update(top_candidates)
        footer_counts.update(bottom_candidates)

    min_occurrences = max(2, math.ceil(len(pages) * threshold))
    headers = {line for line, count in header_counts.items() if count >= min_occurrences}
    footers = {line for line, count in footer_counts.items() if count >= min_occurrences}
    return headers, footers


def strip_headers_footers(
    pages: list[str],
    *,
    min_pages: int = 3,
    threshold: float = 0.6,
    edge_lines: int = 2,
    max_line_length: int = 120,
) -> tuple[list[str], int]:
    """Strip repeating header/footer lines from multi-page documents.

    Returns `(cleaned_pages, removed_line_count)`.
    """
    headers, footers = detect_repeating_headers_footers(
        pages,
        min_pages=min_pages,
        threshold=threshold,
        edge_lines=edge_lines,
        max_line_length=max_line_length,
    )
    if not headers and not footers:
        return pages, 0

    cleaned_pages: list[str] = []
    removed_count = 0

    for page_text in pages:
        lines = page_text.split("\n")
        non_empty_indices = [idx for idx, line in enumerate(lines) if line.strip()]
        drop_indices: set[int] = set()

        for idx in non_empty_indices[:edge_lines]:
            if _normalize_edge_line(lines[idx]) in headers:
                drop_indices.add(idx)

        for idx in non_empty_indices[-edge_lines:]:
            if _normalize_edge_line(lines[idx]) in footers:
                drop_indices.add(idx)

        if drop_indices:
            removed_count += len(drop_indices)
            kept = [line for idx, line in enumerate(lines) if idx not in drop_indices]
            cleaned_pages.append(normalize_whitespace("\n".join(kept)))
        else:
            cleaned_pages.append(page_text)

    return cleaned_pages, removed_count
