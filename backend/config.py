"""Application settings; environment variables override the local .env file."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    api_key: str = ""
    model: str = "gemini-3.5-flash-lite"
    database_path: Path = ROOT / "data" / "receipts.db"
    max_upload_mb: int = 10
    max_pdf_pages: int = 5
    timeout_seconds: int = 40
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_use_tls: bool = True
    dispatch_dry_run: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        db = Path(os.getenv("DATABASE_PATH", "data/receipts.db"))
        smtp_user = os.getenv("SMTP_USERNAME", "").strip()
        return cls(
            api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            database_path=db if db.is_absolute() else ROOT / db,
            max_upload_mb=max(1, int(os.getenv("MAX_UPLOAD_MB", "10"))),
            max_pdf_pages=max(1, int(os.getenv("MAX_PDF_PAGES", "5"))),
            timeout_seconds=max(1, int(os.getenv("GEMINI_TIMEOUT_SECONDS", "40"))),
            smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com",
            smtp_port=max(1, int(os.getenv("SMTP_PORT", "587"))),
            smtp_username=smtp_user,
            smtp_password=os.getenv("SMTP_PASSWORD", "").strip(),
            smtp_from_email=os.getenv("SMTP_FROM_EMAIL", "").strip() or smtp_user,
            smtp_use_tls=_env_bool("SMTP_USE_TLS", True),
            dispatch_dry_run=_env_bool("DISPATCH_DRY_RUN", True),
        )
