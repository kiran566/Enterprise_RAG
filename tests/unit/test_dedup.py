"""Unit tests for SHA-256 hashing, deterministic IDs, and deduplication registries."""

from __future__ import annotations

import hashlib
from pathlib import Path

from enterprise_rag.ingestion.dedup import (
    InMemoryDocumentRegistry,
    JsonManifestRegistry,
    compute_sha256,
    compute_sha256_file,
    deterministic_document_id,
)


def test_compute_sha256_matches_stdlib() -> None:
    payload = b"enterprise rag ingestion"
    assert compute_sha256(payload) == hashlib.sha256(payload).hexdigest()


def test_compute_sha256_file(tmp_path: Path) -> None:
    file_path = tmp_path / "sample.txt"
    payload = b"streaming hash check " * 500
    file_path.write_bytes(payload)

    assert compute_sha256_file(file_path, chunk_size=128) == compute_sha256(payload)


def test_deterministic_document_id_is_stable() -> None:
    digest_a = compute_sha256(b"doc-a")
    digest_b = compute_sha256(b"doc-b")

    assert deterministic_document_id(digest_a) == deterministic_document_id(digest_a)
    assert deterministic_document_id(digest_a) != deterministic_document_id(digest_b)


def test_in_memory_registry() -> None:
    registry = InMemoryDocumentRegistry()
    digest = compute_sha256(b"hello")

    assert registry.get_by_hash(digest) is None
    registry.register(digest, "doc-123", "hello.txt")
    assert registry.get_by_hash(digest) == "doc-123"
    assert len(registry) == 1


def test_json_manifest_registry_persists_across_instances(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifests" / "ingestion.json"
    digest = compute_sha256(b"persisted")

    first = JsonManifestRegistry(manifest_path)
    assert first.get_by_hash(digest) is None
    first.register(digest, "doc-abc", "report.pdf")

    second = JsonManifestRegistry(manifest_path)
    assert second.get_by_hash(digest) == "doc-abc"
    assert len(second) == 1


def test_json_manifest_registry_handles_corrupt_file(tmp_path: Path) -> None:
    manifest_path = tmp_path / "corrupt.json"
    manifest_path.write_text("{not valid json", encoding="utf-8")

    registry = JsonManifestRegistry(manifest_path)
    assert len(registry) == 0
