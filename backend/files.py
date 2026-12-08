"""Validate actual file contents before sending them to Gemini."""

import threading
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

from backend.config import Settings
from backend.errors import AppError

# PDFium is not thread-safe; FastAPI may process uploads on different worker threads.
PDF_LOCK = threading.Lock()
MAX_PIXELS = 25_000_000


@dataclass(frozen=True)
class PreparedFile:
    filename: str
    data: bytes
    mime_type: str


def prepare_file(filename: str, data: bytes, settings: Settings) -> PreparedFile:
    safe_name = PurePosixPath(filename.replace("\\", "/")).name
    safe_name = "".join(char for char in safe_name if char.isprintable())[:200]
    extension = PurePosixPath(safe_name).suffix.lower()
    if extension not in {".png", ".jpg", ".jpeg", ".pdf"}:
        raise AppError(415, "unsupported_file", "Upload a PNG, JPG, JPEG, or PDF receipt.")
    if not data:
        raise AppError(400, "empty_file", "The uploaded file is empty.")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(
            413, "file_too_large", f"Files must be {settings.max_upload_mb} MB or smaller."
        )

    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise AppError(400, "invalid_pdf", "This file does not contain a valid PDF.")
        try:
            with PDF_LOCK, pdfium.PdfDocument(data) as document:
                if not 1 <= len(document) <= settings.max_pdf_pages:
                    raise AppError(
                        400,
                        "pdf_page_limit",
                        f"Upload a PDF with 1–{settings.max_pdf_pages} pages.",
                    )
                # Parse/render each page at low resolution to detect damaged page content.
                for index in range(len(document)):
                    page = document[index]
                    try:
                        width, height = page.get_size()
                        if width <= 0 or height <= 0:
                            raise ValueError("Invalid page dimensions")
                        bitmap = page.render(scale=min(1, 100 / max(width, height)))
                        bitmap.close()
                    finally:
                        page.close()
        except AppError:
            raise
        except (pdfium.PdfiumError, ValueError, OSError):
            raise AppError(
                400,
                "invalid_pdf",
                "The PDF is damaged or password-protected. Upload an unlocked PDF.",
            ) from None
        return PreparedFile(safe_name, data, "application/pdf")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                expected = "PNG" if extension == ".png" else "JPEG"
                if source.format != expected:
                    raise AppError(
                        400,
                        "format_mismatch",
                        "The image contents do not match its filename extension.",
                    )
                if source.width * source.height > MAX_PIXELS:
                    raise AppError(
                        413, "image_too_large", "Use an image with at most 25 megapixels."
                    )
                source.verify()
            with Image.open(BytesIO(data)) as source:
                corrected = ImageOps.exif_transpose(source).convert("RGBA")
                background = Image.new("RGB", corrected.size, "white")
                background.paste(corrected, mask=corrected.getchannel("A"))
                buffer = BytesIO()
                background.save(buffer, format="JPEG", quality=95)
                prepared = buffer.getvalue()
                if len(prepared) > settings.max_upload_mb * 1024 * 1024:
                    raise AppError(
                        413, "image_too_large", "The prepared image is too large. Resize it."
                    )
    except AppError:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise AppError(
            400, "invalid_image", "The image is damaged or cannot be safely opened."
        ) from None
    return PreparedFile(safe_name, prepared, "image/jpeg")
