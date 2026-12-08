"""FastAPI routes for the Part 2 Multi-Agent Expense Dispatcher."""

from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel, Field

from backend.database import Database
from backend.dispatcher.excel import MAX_EXCEL_BYTES
from backend.dispatcher.graph import DispatcherService
from backend.errors import AppError


class DispatchDecisionRequest(BaseModel):
    approved: bool
    note: str | None = Field(default=None, max_length=1000)


def _parse_receipt_ids(raw: str) -> list[int] | None:
    stripped = raw.strip()
    if not stripped:
        return None
    try:
        ids = [int(part.strip()) for part in stripped.split(",") if part.strip()]
    except ValueError:
        raise AppError(
            422, "invalid_receipt_ids", "Receipt IDs must be comma-separated integers."
        ) from None
    if not ids:
        return None
    return ids


def create_dispatcher_router(database: Database, dispatcher: DispatcherService) -> APIRouter:
    router = APIRouter(prefix="/dispatch", tags=["Expense Dispatcher"])

    @router.post("/start", status_code=201)
    def start_dispatch(
        file: UploadFile = File(...),
        receipt_ids: str = Form(default=""),
        dry_run: bool | None = Form(default=None),
    ):
        try:
            data = file.file.read(MAX_EXCEL_BYTES + 1)
        finally:
            file.file.close()
        parsed_ids = _parse_receipt_ids(receipt_ids)
        return dispatcher.start_run(
            receipt_ids=parsed_ids,
            excel_bytes=data,
            excel_filename=file.filename or "recipients.xlsx",
            dry_run=dry_run,
        )

    @router.post("/{run_id}/decision")
    def decide_dispatch(run_id: int, body: DispatchDecisionRequest):
        return dispatcher.decide_run(run_id, body.approved, body.note)

    @router.get("/runs")
    def list_dispatch_runs(
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0),
    ):
        return database.list_dispatch_runs(limit=limit, offset=offset)

    @router.get("/runs/{run_id}")
    def get_dispatch_run(run_id: int):
        run = database.get_dispatch_run(run_id)
        if run is None:
            raise AppError(404, "dispatch_run_not_found", f"Dispatch run #{run_id} was not found.")
        return run

    return router

