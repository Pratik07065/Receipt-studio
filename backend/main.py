"""FastAPI routes: validate → extract → check → persist → respond."""

import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse

from backend.config import Settings
from backend.database import Database
from backend.dispatcher.graph import DispatcherService
from backend.dispatcher.routes import create_dispatcher_router
from backend.errors import AppError
from backend.extraction import GeminiExtractor
from backend.files import prepare_file
from backend.schemas import ReceiptRecord, check_consistency

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    extractor=None,
    dispatcher: DispatcherService | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    database = Database(settings.database_path)
    engine = extractor if extractor is not None else GeminiExtractor(settings)
    dispatch_service = (
        dispatcher if dispatcher is not None else DispatcherService(settings, database)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database.initialize()
        yield

    app = FastAPI(
        title="Receipt Studio API",
        version="1.0.0",
        lifespan=lifespan,
        description="Local receipt extraction with Gemini and SQLite. "
        "Money values are serialized as decimal strings.",
    )

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(sqlite3.Error)
    async def database_error_handler(request: Request, exc: sqlite3.Error):
        logger.error("SQLite operation failed (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "database_error",
                    "message": "Storage is unavailable. Please try again.",
                }
            },
        )

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "gemini_configured": bool(settings.api_key),
            "model": settings.model,
            "max_upload_mb": settings.max_upload_mb,
            "max_pdf_pages": settings.max_pdf_pages,
        }

    @app.post("/upload", response_model=ReceiptRecord, status_code=201)
    def upload(file: UploadFile = File(...)):
        # This sync endpoint runs in FastAPI's thread pool, keeping slow inference
        # off the event loop. Read at most the configured limit plus one byte.
        try:
            data = file.file.read(settings.max_upload_mb * 1024 * 1024 + 1)
        finally:
            file.file.close()
        prepared = prepare_file(file.filename or "", data, settings)
        receipt = engine.extract(prepared)
        if receipt.document_type != "receipt":
            message = (
                "Upload one receipt per file."
                if receipt.document_type == "multiple_receipts"
                else "The document does not appear to be a receipt."
            )
            raise AppError(422, "not_single_receipt", message)
        if (
            not receipt.line_items
            and receipt.merchant_name is None
            and receipt.total_amount is None
        ):
            raise AppError(
                422, "unreadable_receipt", "No usable receipt information could be read."
            )
        return database.save(prepared.filename, check_consistency(receipt))

    @app.get("/receipts", response_model=list[ReceiptRecord])
    def receipts(limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0)):
        return database.list_receipts(limit, offset)

    app.include_router(create_dispatcher_router(database, dispatch_service))

    return app


app = create_app()
