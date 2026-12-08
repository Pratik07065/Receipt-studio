"""Application settings; environment variables override the local .env file."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    api_key: str = ""
    model: str = "gemini-3.5-flash-lite"
    database_path: Path = ROOT / "data" / "receipts.db"
    max_upload_mb: int = 10
    max_pdf_pages: int = 5
    timeout_seconds: int = 40

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        db = Path(os.getenv("DATABASE_PATH", "data/receipts.db"))
        return cls(
            api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            database_path=db if db.is_absolute() else ROOT / db,
            max_upload_mb=max(1, int(os.getenv("MAX_UPLOAD_MB", "10"))),
            max_pdf_pages=max(1, int(os.getenv("MAX_PDF_PAGES", "5"))),
            timeout_seconds=max(1, int(os.getenv("GEMINI_TIMEOUT_SECONDS", "40"))),
        )
