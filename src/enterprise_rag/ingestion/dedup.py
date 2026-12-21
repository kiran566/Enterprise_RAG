"""SHA-256 content hashing, deterministic IDs, and deduplication registries."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol


def compute_sha256(data: bytes) -> str:
    """Return the lowercase SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def compute_sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Stream-hash a file on disk to avoid loading huge files into RAM."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def deterministic_document_id(content_hash: str) -> str:
    """Derive a stable UUID5 document ID from its SHA-256 content hash."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"enterprise-rag:document:{content_hash}"))


class DocumentRegistry(Protocol):
    """Contract for deduplication stores (in-memory, JSON manifest, or Stage 2 Postgres)."""

    def get_by_hash(self, content_hash: str) -> str | None:
        """Return existing `document_id` if `content_hash` was already ingested."""
        ...

    def register(self, content_hash: str, document_id: str, filename: str) -> None:
        """Record a newly ingested document hash."""
        ...


class InMemoryDocumentRegistry:
    """Ephemeral in-memory registry useful for tests and single-run batch jobs."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, str]] = {}

    def get_by_hash(self, content_hash: str) -> str | None:
        entry = self._entries.get(content_hash)
        return entry["document_id"] if entry else None

    def register(self, content_hash: str, document_id: str, filename: str) -> None:
        self._entries[content_hash] = {
            "document_id": document_id,
            "filename": filename,
            "ingested_at": datetime.now(UTC).isoformat(),
        }

    def __len__(self) -> int:
        return len(self._entries)


class JsonManifestRegistry:
    """File-backed SHA-256 registry used until PostgreSQL is added in Stage 2.

    Uses atomic temp-file replacement so crashes never corrupt the manifest.
    """

    def __init__(self, manifest_path: Path) -> None:
        self.manifest_path = Path(manifest_path)
        self._entries: dict[str, dict[str, str]] = self._load()

    def _load(self) -> dict[str, dict[str, str]]:
        if not self.manifest_path.exists():
            return {}
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}

    def _save(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=self.manifest_path.parent,
            prefix=".manifest_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                json.dump(self._entries, tmp_file, indent=2, sort_keys=True)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, self.manifest_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def get_by_hash(self, content_hash: str) -> str | None:
        entry = self._entries.get(content_hash)
        return str(entry["document_id"]) if entry and "document_id" in entry else None

    def register(self, content_hash: str, document_id: str, filename: str) -> None:
        self._entries[content_hash] = {
            "document_id": document_id,
            "filename": filename,
            "ingested_at": datetime.now(UTC).isoformat(),
        }
        self._save()

    def __len__(self) -> int:
        return len(self._entries)
