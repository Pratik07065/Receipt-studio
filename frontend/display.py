"""Small reusable result renderer."""

import json
from decimal import Decimal

import streamlit as st


def money(value, currency=None):
    if value is None:
        return "Not available"
    number = format(Decimal(str(value)), ",f")
    return f"{currency} {number}" if currency else number


def render_receipt(record: dict, key_prefix: str):
    receipt = record["extracted_json"]
    st.subheader("Receipt details")
    st.text(receipt["merchant_name"] or "Merchant not identified")
    st.caption(f"Receipt #{record['id']} · {record['filename']}")
    date_col, total_col = st.columns(2)
    date_col.metric("Receipt date", receipt["date"] or "Not available", border=True)
    total_col.metric("Total", money(receipt["total_amount"], receipt.get("currency")), border=True)
    tax_col, tip_col = st.columns(2)
    tax_col.metric("Tax", money(receipt["tax"], receipt.get("currency")))
    tip_col.metric("Tip", money(receipt["tip"], receipt.get("currency")))
    st.caption("Not available means absent or unreadable; it does not mean zero.")
    st.markdown("**Line items**")
    if receipt["line_items"]:
        st.dataframe(
            [
                {"Item": item["name"], "Line total": money(item["price"], receipt.get("currency"))}
                for item in receipt["line_items"]
            ],
            hide_index=True,
            width="stretch",
            alt="Purchased items and the printed total for each receipt line.",
            key=f"{key_prefix}_items",
        )
    else:
        st.info("No line items could be identified.")
    for warning in receipt.get("warnings", []):
        st.warning(warning)
    st.caption("Review the extracted values against the original receipt before using them.")
    with st.expander("View extracted JSON"):
        st.json(receipt)
    st.download_button(
        "Download JSON",
        json.dumps(record, indent=2),
        file_name=f"receipt-{record['id']}.json",
        mime="application/json",
        icon=":material/download:",
        key=f"{key_prefix}_download",
        on_click="ignore",
    )


def render_dispatch_run(run: dict, key_prefix: str):
    status = run["status"]
    mode_label = "Dry run" if run.get("dry_run") else "Live SMTP"
    st.subheader(f"Dispatch Run #{run['id']} · {mode_label}")
    if status == "pending_approval":
        st.info("Waiting for human approval before dispatching emails.")
    elif status == "sent":
        st.success("Expense summary approved and dispatched to all recipients.")
    elif status == "review":
        st.warning("Held for human review; no emails were sent.")
    elif status == "partial_failure":
        st.warning("Some emails were sent, while others failed. Check the execution log below.")
    else:
        st.error("Email dispatch failed. Check the execution log below.")

    analysis = run.get("analysis", {})
    totals = analysis.get("totals_by_currency", {})
    if totals:
        cols = st.columns(len(totals))
        for col, (currency, total) in zip(cols, totals.items()):
            col.metric(f"Total ({currency})", money(total, currency), border=True)

    items = analysis.get("categorized_items", [])
    if items:
        st.markdown("**Agent 1 · Categorized Expenses**")
        st.dataframe(
            [
                {
                    "ID": item["receipt_id"],
                    "Merchant": item["merchant_name"],
                    "Date": item["date"],
                    "Category": item["category"],
                    "Amount": money(item["total_amount"], item["currency"]),
                    "Rationale": item["rationale"],
                }
                for item in items
            ],
            hide_index=True,
            width="stretch",
            key=f"{key_prefix}_categorized",
        )

    for flag in analysis.get("validation_flags", []):
        st.warning(flag)

    with st.expander("Agent 2 · Formal Expense Summary Preview", expanded=True):
        st.caption(f"Subject: {run.get('report_subject', '')}")
        st.markdown(run.get("report_markdown", ""))

    recipients = run.get("recipients", {})
    valid = recipients.get("valid", [])
    invalid = recipients.get("invalid", [])
    st.markdown(f"**Agent 3 · Excel Recipients** ({len(valid)} valid, {len(invalid)} skipped)")
    if valid:
        st.dataframe(
            [
                {
                    "Row": rec["row_number"],
                    "Name": rec["name"],
                    "Email": rec["email"],
                    "Department": rec["department"],
                }
                for rec in valid
            ],
            hide_index=True,
            width="stretch",
            key=f"{key_prefix}_valid_recipients",
        )
    if invalid:
        st.warning(f"{len(invalid)} Excel row(s) were skipped due to validation issues.")
        st.dataframe(invalid, hide_index=True, width="stretch", key=f"{key_prefix}_invalid_recipients")

    logs = run.get("execution_logs", [])
    if logs:
        counts = run.get("log_counts", {})
        st.markdown(
            f"**Execution Log** — Sent: {counts.get('sent', 0)} · "
            f"Failed: {counts.get('failed', 0)} · Pending: {counts.get('pending', 0)}"
        )
        st.dataframe(
            [
                {
                    "Recipient": log.get("recipient_name") or "",
                    "Email": log["recipient_email"],
                    "Department": log.get("department") or "",
                    "Status": log["status"].upper(),
                    "Details": log.get("error_message") or "OK",
                    "Timestamp (UTC)": log["logged_at"],
                }
                for log in logs
            ],
            hide_index=True,
            width="stretch",
            key=f"{key_prefix}_logs",
        )
