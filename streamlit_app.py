"""Run with: python -m streamlit run streamlit_app.py"""

import hashlib
import os
import warnings
from io import BytesIO

import streamlit as st
from PIL import Image, ImageOps

from frontend import api
from frontend.display import money, render_receipt

st.set_page_config(
    page_title="Receipt studio | Extract & review",
    page_icon=":material/receipt_long:",
    layout="wide",
)

for name, default in {
    "latest_receipt": None,
    "successful_hash": None,
    "history_records": None,
    "history_offset": 0,
    "history_error": None,
}.items():
    if name not in st.session_state:
        st.session_state[name] = default

st.title(":material/receipt_long: Receipt studio")
st.markdown("Turn a receipt into organized, searchable information.")
st.caption("Upload a photo or PDF, review the extracted details, and keep your receipt history.")

upload_tab, history_tab = st.tabs(["Upload receipt", "Receipt history"])

with upload_tab:
    upload_col, result_col = st.columns([1, 1.4], gap="large")
    with upload_col:
        with st.container(border=True):
            st.subheader("Add a receipt")
            max_mb = max(1, int(os.getenv("MAX_UPLOAD_MB", "10")))
            max_pages = max(1, int(os.getenv("MAX_PDF_PAGES", "5")))
            st.caption(f"One receipt per file · Up to {max_mb} MB · PDFs up to {max_pages} pages")
            uploaded = st.file_uploader(
                "Choose a receipt",
                type=["png", "jpg", "jpeg", "pdf"],
                max_upload_size=max_mb,
                key="receipt_file",
            )
            st.caption(
                "Receipt content is sent to Google Gemini for extraction. "
                "Use sample or redacted receipts for this demo."
            )
            current_hash = None
            valid_preview = True
            data = b""
            if uploaded is not None:
                data = uploaded.getvalue()
                current_hash = hashlib.sha256(data).hexdigest()
                if uploaded.name.lower().endswith(".pdf"):
                    st.info(
                        f"PDF selected · {len(data) / 1024:.0f} KB. All receipt pages will be read."
                    )
                else:
                    try:
                        with warnings.catch_warnings():
                            warnings.simplefilter("error", Image.DecompressionBombWarning)
                            with Image.open(BytesIO(data)) as preview:
                                if preview.width * preview.height > 25_000_000:
                                    raise ValueError("Image too large")
                                thumbnail = ImageOps.exif_transpose(preview)
                                thumbnail.thumbnail((700, 800))
                                st.image(
                                    thumbnail,
                                    width="stretch",
                                    alt="Uploaded receipt for comparison with extracted details.",
                                )
                    except (
                        OSError,
                        ValueError,
                        Image.DecompressionBombError,
                        Image.DecompressionBombWarning,
                    ):
                        st.error(
                            "This image cannot be previewed. Choose a valid image under 25 megapixels."
                        )
                        valid_preview = False

            already_saved = (
                current_hash is not None and current_hash == st.session_state.successful_hash
            )
            if st.button(
                "Extract receipt",
                type="primary",
                icon=":material/document_scanner:",
                width="stretch",
                key="extract_receipt",
                disabled=uploaded is None or already_saved or not valid_preview,
            ):
                assert uploaded is not None  # The button is disabled until a file is selected.
                upload_error = None
                with st.status("Reading your receipt…", expanded=True) as status:
                    st.write("Checking the file, extracting fields, and saving the result.")
                    try:
                        record = api.upload_receipt(
                            uploaded.name, data, uploaded.type or "application/octet-stream"
                        )
                        st.session_state.latest_receipt = record
                        st.session_state.successful_hash = current_hash
                        st.session_state.history_records = None
                        st.session_state.history_offset = 0
                        status.update(
                            label="Receipt extracted and saved", state="complete", expanded=False
                        )
                        st.rerun()
                    except api.APIError as exc:
                        status.update(label="Receipt could not be processed", state="error")
                        upload_error = str(exc)
                if upload_error:
                    st.error(upload_error)
            if already_saved:
                st.success("This receipt is saved. Choose another file to extract a new receipt.")

    with result_col:
        latest = st.session_state.latest_receipt
        if latest and current_hash == st.session_state.successful_hash:
            render_receipt(latest, "latest")
        else:
            with st.container(border=True):
                st.subheader("Your receipt, organized")
                st.markdown(
                    "**1. Upload** a clear image or PDF.\n\n"
                    "**2. Extract** merchant, date, items, and amounts.\n\n"
                    "**3. Review** the result and find it again in receipt history."
                )
                st.info("Extracted details will appear here.")

with history_tab:
    st.subheader("Saved receipts")
    st.caption(
        "Records are stored locally and remain available after a restart. Newest receipts appear first."
    )
    if st.button("Refresh history", icon=":material/refresh:", key="refresh_history"):
        st.session_state.history_records = None
        st.session_state.history_offset = 0
    if st.session_state.history_records is None:
        try:
            st.session_state.history_records = api.get_receipts(st.session_state.history_offset)
            st.session_state.history_error = None
        except api.APIError as exc:
            st.session_state.history_records = []
            st.session_state.history_error = str(exc)
    if st.session_state.history_error:
        st.error(st.session_state.history_error)
    records = st.session_state.history_records
    if records:
        st.dataframe(
            [
                {
                    "ID": record["id"],
                    "File": record["filename"],
                    "Merchant": record["merchant_name"] or "Not available",
                    "Receipt date": record["date"] or "Not available",
                    "Total": money(
                        record["total_amount"], record["extracted_json"].get("currency")
                    ),
                    "Saved (UTC)": record["created_at"],
                }
                for record in records
            ],
            hide_index=True,
            width="stretch",
            key="receipt_history",
            alt="Saved receipts with merchant, receipt date, total amount, and processing time.",
        )
        by_id = {record["id"]: record for record in records}
        selected_id = st.selectbox(
            "Choose a receipt to inspect",
            list(by_id),
            key="selected_receipt",
            format_func=lambda value: f"#{value} · {by_id[value]['filename']}",
        )
        if selected_id is not None:
            with st.expander("Selected receipt details", expanded=True):
                render_receipt(by_id[selected_id], "history")
    elif not st.session_state.history_error:
        st.info("No receipts on this page yet. Upload a receipt to get started.")
    with st.container(horizontal=True):
        if st.button("Newer", key="newer", disabled=st.session_state.history_offset == 0):
            st.session_state.history_offset = max(0, st.session_state.history_offset - 100)
            st.session_state.history_records = None
            st.rerun()
        if st.button("Older", key="older", disabled=len(records) < 100):
            st.session_state.history_offset += 100
            st.session_state.history_records = None
            st.rerun()
