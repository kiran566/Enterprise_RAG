"""Core config (pydantic-settings), structured logging, and custom exceptions."""

from enterprise_rag.core.config import Settings, get_settings
from enterprise_rag.core.exceptions import (
    DocumentParsingError,
    DuplicateDocumentError,
    EnterpriseRAGError,
    FileValidationError,
    IngestionError,
    OCRError,
    OCRUnavailableError,
    UnsupportedFileTypeError,
)
from enterprise_rag.core.logging import configure_logging, get_logger

__all__ = [
    "DocumentParsingError",
    "DuplicateDocumentError",
    "EnterpriseRAGError",
    "FileValidationError",
    "IngestionError",
    "OCRError",
    "OCRUnavailableError",
    "Settings",
    "UnsupportedFileTypeError",
    "configure_logging",
    "get_logger",
    "get_settings",
]
