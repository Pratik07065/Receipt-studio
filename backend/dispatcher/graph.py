"""LangGraph StateGraph orchestrating the sequential 4-agent workflow with HITL."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict, cast
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from backend.config import Settings
from backend.database import Database
from backend.dispatcher.agents import ExpenseAgents
from backend.errors import AppError


class ExpenseDispatchState(TypedDict, total=False):
    receipts: list[dict[str, Any]]
    excel_bytes: bytes
    excel_filename: str
    dry_run: bool
    analysis: dict[str, Any]
    report_subject: str
    report_markdown: str
    report_html: str
    recipients: dict[str, Any]
    approval_status: Literal["pending", "approved", "review"]
    reviewer_note: str | None
    dispatch_results: list[dict[str, Any]]


def build_dispatcher_graph(agents: ExpenseAgents, database: Database, checkpointer: Any):
    """Build and compile the LangGraph sequential workflow with an approval interrupt."""

    def expense_analyzer_node(state: ExpenseDispatchState) -> dict[str, Any]:
        receipt_ids = [item["id"] for item in state.get("receipts", [])]
        records = database.get_receipts_by_ids(receipt_ids)
        analysis = agents.analyze_expenses(records)
        return {"analysis": analysis}

    def report_generator_node(state: ExpenseDispatchState) -> dict[str, Any]:
        report = agents.generate_report(state["analysis"])
        return {
            "report_subject": report["report_subject"],
            "report_markdown": report["report_markdown"],
            "report_html": report["report_html"],
        }

    def recipient_manager_node(state: ExpenseDispatchState) -> dict[str, Any]:
        recipients = agents.validate_recipients(
            state["excel_bytes"], state.get("excel_filename", "recipients.xlsx")
        )
        return {"recipients": recipients, "approval_status": "pending"}

    def human_approval_node(state: ExpenseDispatchState) -> dict[str, Any]:
        decision = interrupt(
            {
                "totals_by_currency": state["analysis"]["totals_by_currency"],
                "valid_recipient_count": len(state["recipients"]["valid"]),
                "invalid_recipient_count": len(state["recipients"]["invalid"]),
                "report_subject": state["report_subject"],
            }
        )
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else False
        note = decision.get("note") if isinstance(decision, dict) else None
        return {
            "approval_status": "approved" if approved else "review",
            "reviewer_note": note,
        }

    def route_after_approval(state: ExpenseDispatchState) -> Literal["email_dispatcher", "review_handler"]:
        if state.get("approval_status") == "approved":
            return "email_dispatcher"
        return "review_handler"

    def review_handler_node(state: ExpenseDispatchState) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        pending_logs = [
            {
                "recipient_name": rec["name"],
                "recipient_email": rec["email"],
                "department": rec["department"],
                "status": "pending",
                "error_message": "Held for human review.",
                "logged_at": now,
            }
            for rec in state["recipients"]["valid"]
        ]
        return {"dispatch_results": pending_logs}

    def email_dispatcher_node(state: ExpenseDispatchState) -> dict[str, Any]:
        results = agents.dispatch_emails(
            recipients=state["recipients"]["valid"],
            subject=state["report_subject"],
            markdown_body=state["report_markdown"],
            html_body=state["report_html"],
            dry_run=bool(state.get("dry_run", True)),
        )
        return {"dispatch_results": results}

    builder = StateGraph(cast(Any, ExpenseDispatchState))
    builder.add_node("expense_analyzer", expense_analyzer_node)
    builder.add_node("report_generator", report_generator_node)
    builder.add_node("recipient_manager", recipient_manager_node)
    builder.add_node("human_approval", human_approval_node)
    builder.add_node("review_handler", review_handler_node)
    builder.add_node("email_dispatcher", email_dispatcher_node)

    builder.add_edge(START, "expense_analyzer")
    builder.add_edge("expense_analyzer", "report_generator")
    builder.add_edge("report_generator", "recipient_manager")
    builder.add_edge("recipient_manager", "human_approval")
    builder.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {"email_dispatcher": "email_dispatcher", "review_handler": "review_handler"},
    )
    builder.add_edge("email_dispatcher", END)
    builder.add_edge("review_handler", END)

    return builder.compile(checkpointer=checkpointer)


class DispatcherService:
    """High-level coordinator bridging FastAPI routes, LangGraph checkpoints, and SQLite logs."""

    def __init__(
        self,
        settings: Settings,
        database: Database,
        agents: ExpenseAgents | None = None,
    ):
        self.settings = settings
        self.database = database
        self.agents = agents or ExpenseAgents(settings)

    @property
    def checkpoint_path(self) -> Path:
        return self.settings.database_path.parent / "checkpoints.db"

    def start_run(
        self,
        receipt_ids: list[int] | None,
        excel_bytes: bytes,
        excel_filename: str,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        records = self.database.get_receipts_by_ids(receipt_ids)
        if not records:
            raise AppError(
                422,
                "no_receipts",
                "No saved receipts matched your selection. Upload a receipt first.",
            )

        effective_dry_run = self.settings.dispatch_dry_run if dry_run is None else dry_run
        thread_id = uuid4().hex
        selected_ids = [rec.id for rec in records]
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

        with SqliteSaver.from_conn_string(str(self.checkpoint_path)) as checkpointer:
            graph = build_dispatcher_graph(self.agents, self.database, checkpointer)
            config: Any = {"configurable": {"thread_id": thread_id}}
            graph.invoke(
                {
                    "receipts": [{"id": rec.id} for rec in records],
                    "excel_bytes": excel_bytes,
                    "excel_filename": excel_filename,
                    "dry_run": effective_dry_run,
                },
                config=config,
            )
            snapshot = graph.get_state(config)
            values = snapshot.values

        now = datetime.now(UTC).isoformat()
        run_id = self.database.create_dispatch_run(
            thread_id=thread_id,
            status="pending_approval",
            dry_run=effective_dry_run,
            receipt_ids=selected_ids,
            analysis=values["analysis"],
            report_subject=values["report_subject"],
            report_markdown=values["report_markdown"],
            report_html=values["report_html"],
            recipients=values["recipients"],
        )
        pending_logs = [
            {
                "recipient_name": rec["name"],
                "recipient_email": rec["email"],
                "department": rec["department"],
                "status": "pending",
                "error_message": None,
                "logged_at": now,
            }
            for rec in values["recipients"]["valid"]
        ]
        self.database.replace_execution_logs(run_id, pending_logs)
        result = self.database.get_dispatch_run(run_id)
        assert result is not None
        return result

    def decide_run(
        self, run_id: int, approved: bool, note: str | None = None
    ) -> dict[str, Any]:
        existing = self.database.get_dispatch_run(run_id)
        if existing is None:
            raise AppError(404, "dispatch_run_not_found", f"Dispatch run #{run_id} was not found.")
        if existing["status"] != "pending_approval":
            raise AppError(
                409,
                "dispatch_already_decided",
                f"Dispatch run #{run_id} is already in '{existing['status']}' state.",
            )

        with SqliteSaver.from_conn_string(str(self.checkpoint_path)) as checkpointer:
            graph = build_dispatcher_graph(self.agents, self.database, checkpointer)
            config: Any = {"configurable": {"thread_id": existing["thread_id"]}}
            final_state = graph.invoke(
                Command(resume={"approved": approved, "note": note}),
                config=config,
            )

        results = final_state.get("dispatch_results", [])
        if not approved:
            final_status = "review"
        elif results and all(item["status"] == "sent" for item in results):
            final_status = "sent"
        elif any(item["status"] == "sent" for item in results):
            final_status = "partial_failure"
        else:
            final_status = "failed"

        self.database.update_dispatch_run(run_id, final_status, reviewer_note=note)
        self.database.replace_execution_logs(run_id, results)
        updated = self.database.get_dispatch_run(run_id)
        assert updated is not None
        return updated
