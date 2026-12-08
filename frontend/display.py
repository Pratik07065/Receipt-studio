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
