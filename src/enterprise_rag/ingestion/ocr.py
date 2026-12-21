"""Tesseract OCR wrapper with light Pillow preprocessing and graceful fallback."""

from __future__ import annotations

import io
import shutil
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from enterprise_rag.core.exceptions import OCRError, OCRUnavailableError

_COMMON_WINDOWS_TESSERACT_PATHS = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)


@dataclass(slots=True)
class OCRResult:
    """Extracted text and mean word confidence from OCR."""

    text: str
    confidence: float | None = None


def resolve_tesseract_cmd(explicit_cmd: str | None = None) -> str | None:
    """Locate the Tesseract executable from explicit config, PATH, or common paths."""
    if explicit_cmd:
        return explicit_cmd if Path(explicit_cmd).exists() or shutil.which(explicit_cmd) else None

    from_path = shutil.which("tesseract")
    if from_path:
        return from_path

    for candidate in _COMMON_WINDOWS_TESSERACT_PATHS:
        if candidate.exists():
            return str(candidate)
    return None


class TesseractOCR:
    """Local OCR engine backed by Tesseract via `pytesseract`."""

    def __init__(self, *, tesseract_cmd: str | None = None, default_lang: str = "eng") -> None:
        self.default_lang = default_lang
        self.tesseract_cmd = resolve_tesseract_cmd(tesseract_cmd)

    def is_available(self) -> bool:
        """Return True if a usable Tesseract binary is available."""
        if not self.tesseract_cmd:
            return False
        try:
            import pytesseract  # noqa: F401
        except ImportError:
            return False
        return True

    @staticmethod
    def preprocess_image(image_bytes: bytes) -> Image.Image:
        """Apply light grayscale + autocontrast preprocessing for cleaner OCR."""
        image = Image.open(io.BytesIO(image_bytes))
        grayscale = ImageOps.grayscale(image)
        return ImageOps.autocontrast(grayscale)

    def extract_text(self, image_bytes: bytes, *, lang: str | None = None) -> OCRResult:
        """Run Tesseract OCR on image bytes and return text + mean word confidence."""
        if not self.is_available():
            raise OCRUnavailableError(
                "Tesseract OCR binary was not found. Install Tesseract and add it to PATH "
                "or set TESSERACT_CMD in your .env file."
            )

        try:
            import pytesseract
        except ImportError as exc:
            raise OCRUnavailableError("pytesseract is not installed.") from exc

        assert self.tesseract_cmd is not None
        pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd

        language = lang or self.default_lang
        try:
            image = self.preprocess_image(image_bytes)
            data = pytesseract.image_to_data(
                image,
                lang=language,
                output_type=pytesseract.Output.DICT,
            )
            text = pytesseract.image_to_string(image, lang=language)
        except Exception as exc:
            raise OCRError(f"Tesseract OCR failed: {exc}") from exc

        confidences: list[float] = []
        for raw_conf, raw_text in zip(data.get("conf", []), data.get("text", []), strict=False):
            if not str(raw_text).strip():
                continue
            try:
                score = float(raw_conf)
            except (TypeError, ValueError):
                continue
            if score >= 0:
                confidences.append(score / 100.0)

        mean_conf = round(sum(confidences) / len(confidences), 4) if confidences else None
        return OCRResult(text=text.strip(), confidence=mean_conf)
