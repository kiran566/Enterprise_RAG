"""Application configuration loaded from environment variables and `.env`."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central settings for the Enterprise RAG system.

    Unknown keys in `.env` are ignored so future-stage variables (Postgres,
    Qdrant, LLM, Redis) can live in the same `.env` file without breaking Stage 1.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    app_env: str = Field(default="development", description="Environment name.")
    log_level: str = Field(default="INFO", description="Root logging level.")

    # Paths
    raw_data_dir: Path = Field(default=Path("data/raw"))
    processed_data_dir: Path = Field(default=Path("data/processed"))
    ingestion_manifest_path: Path = Field(
        default=Path("data/processed/ingestion_manifest.json"),
        description="JSON registry tracking SHA-256 hashes until PostgreSQL arrives in Stage 2.",
    )

    # Ingestion & validation (Stage 1)
    max_file_size_mb: float = Field(default=50.0, gt=0)
    strip_headers_footers: bool = Field(default=True)
    header_footer_min_pages: int = Field(default=3, ge=2)
    header_footer_threshold: float = Field(default=0.6, gt=0.0, le=1.0)
    header_footer_edge_lines: int = Field(default=2, ge=1)

    # OCR (Stage 1)
    ocr_enabled: bool = Field(default=True)
    tesseract_cmd: str | None = Field(
        default=None,
        description="Optional explicit path to the Tesseract executable.",
    )
    ocr_language: str = Field(default="eng")
    ocr_dpi: int = Field(default=200, ge=72, le=600)
    ocr_min_text_chars: int = Field(
        default=40,
        ge=0,
        description="Pages with fewer extracted characters are flagged as potentially scanned.",
    )
    ocr_min_alpha_ratio: float = Field(
        default=0.4,
        ge=0.0,
        le=1.0,
        description="Minimum ratio of alphabetic characters before text is treated as OCR garbage.",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton `Settings` instance."""
    return Settings()
