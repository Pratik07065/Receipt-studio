# Receipt studio

A local receipt extraction application built for the mandatory ML Engineer intern assessment. Upload an image or PDF, extract structured fields with Gemini, and browse saved receipts.

## Stack

| Layer | Technology | Reason |
| --- | --- | --- |
| Interface | Streamlit | Python upload controls, status messages, and tables |
| REST API | FastAPI + Uvicorn | Separate, documented backend |
| Extraction | Gemini via Google Gen AI SDK | Multimodal extraction with structured JSON output |
| Validation | Pydantic | Explicit schema and validation before persistence |
| File handling | Pillow + pypdfium2 | Verify image contents, orientation, and PDF pages |
| Storage | SQLite | Persistent local database without another server |

No model training, LangChain, LangGraph, paid inference, or agent workflow is required for this implementation.

## Setup (Windows PowerShell)

Run commands from the project root. Python 3.12 is the tested runtime.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

If the environment already exists, skip creating it. Runtime-only installation can use `requirements.txt`. Exact tested dependency versions are recorded in `requirements-lock.txt`; install that file to reproduce the complete development environment.

Create local configuration if it does not already exist:

```powershell
Copy-Item .env.example .env
```

Edit `.env` locally and set `GEMINI_API_KEY` to your free-tier key. Do not paste it into source files or commit it. An existing environment variable takes precedence over `.env`, so the key can also be supplied by your shell or IDE.

Set `GEMINI_MODEL` to a model with image/PDF input, structured output, and available free quota on your project. The example configuration contains the model selected during development. Check [Google pricing](https://ai.google.dev/gemini-api/docs/pricing) and [your active limits](https://aistudio.google.com/rate-limit). Listing a model does not prove that your project can use it. This app cannot inspect or enforce your project's billing tier: use your free-tier project and do not enable billing for this assessment. It does not automatically switch models or upgrade your account.

### Start the backend — terminal 1

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

### Start the frontend — terminal 2

```powershell
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py --server.port 8501
```

Open [the app](http://127.0.0.1:8501) and [interactive API documentation](http://127.0.0.1:8000/docs).

Alternatively, use VS Code **Terminal → Run Task → Receipt studio** to start both processes. Stop each terminal with Ctrl+C. Restart the backend after changing its environment configuration.

On macOS/Linux, create the environment with `python3 -m venv .venv` and use `.venv/bin/python` in place of the Windows interpreter path.

## Try the application

1. Select [a synthetic sample receipt](samples/) in **Upload receipt**.
2. Click **Extract receipt**. Wait for the completion message.
3. Compare merchant, date, items, total, tax, and tip with the original.
4. Open **Receipt history** and inspect the saved record.
5. Restart the backend and refresh history to demonstrate persistence.

Uploads go to Google Gemini. Free-tier data may be used to improve Google's products; use synthetic or redacted receipts. The local app stores extracted data, not permanent copies of uploaded files. The database and local configuration are ignored by Git.

## Architecture

```mermaid
flowchart TD
    User[User] --> UI[Streamlit]
    UI -->|POST /upload| API[FastAPI]
    API --> Files[Validate and prepare file]
    Files --> Gemini[Gemini API]
    Gemini --> Schema[Pydantic validation]
    Schema --> Checks[Consistency warnings]
    Checks --> DB[(SQLite)]
    DB -->|Saved record| API
    API -->|JSON response| UI
    UI -->|GET /receipts| History[FastAPI history endpoint]
    History -->|Read| DB
    History -->|Records| UI
```

Streamlit never opens SQLite or calls Gemini. File handling, extraction, and persistence are ordinary backend modules, not separate servers. The synchronous upload route runs in FastAPI's thread pool so inference does not block the event loop. PDFium access is serialized because the library is not thread-safe.

## Code map

| File | Responsibility |
| --- | --- |
| [streamlit_app.py](streamlit_app.py) | Upload and history interface; session state prevents rerun-triggered extraction |
| [frontend/api.py](frontend/api.py) | HTTP calls and user-facing request errors |
| [frontend/display.py](frontend/display.py) | Receipt summary, line items, and JSON download |
| [backend/main.py](backend/main.py) | API routes and orchestration |
| [backend/config.py](backend/config.py) | Environment configuration |
| [backend/files.py](backend/files.py) | File signatures, limits, image preparation, PDF validation |
| [backend/extraction.py](backend/extraction.py) | Prompt, structured Gemini request, timeout/error handling |
| [backend/schemas.py](backend/schemas.py) | Pydantic contracts and amount consistency checks |
| [backend/database.py](backend/database.py) | Parameterized SQL, transactions, and connection lifecycle |
| [tests/](tests/) | API, extraction, schema, and Streamlit interaction tests |

## API

### `POST /upload`

Multipart form field: `file`. Supported extensions: `.png`, `.jpg`, `.jpeg`, `.pdf`. The backend checks file contents, not just the extension or supplied MIME type.

```powershell
curl.exe -F "file=@samples/01-cafe.png" http://127.0.0.1:8000/upload
```

Returns **201** after extraction and successful persistence. Example shape (values are illustrative):

```json
{
  "id": 1,
  "filename": "01-cafe.png",
  "merchant_name": "Corner Cafe",
  "date": "2026-12-08",
  "total_amount": "315.00",
  "extracted_json": {
    "document_type": "receipt",
    "merchant_name": "Corner Cafe",
    "date": "2026-12-08",
    "line_items": [
      {"name": "Coffee", "price": "120.00"},
      {"name": "Sandwich", "price": "180.00"}
    ],
    "total_amount": "315.00",
    "tax": "15.00",
    "tip": null,
    "currency": "INR",
    "warnings": []
  },
  "created_at": "2026-12-08T06:00:00+00:00"
}
```

Money is represented by decimal strings in JSON and SQLite TEXT columns to preserve exact values. Calculations use Python `Decimal`. `extracted_json` is a JSON object in the API response and serialized JSON text in SQLite.

Missing/unreadable values remain `null`, including absent tax/tip. Dates are ISO dates only when unambiguous. Each item price means its printed line total. Discounts may be negative. The document classification rejects non-receipts and files containing multiple independent receipts. These classifications are model predictions, not guarantees.

### `GET /receipts?limit=100&offset=0`

Returns **200** and a list of receipt records, newest first. `limit` accepts 1–100; `offset` is non-negative. The frontend supports paging through older records. An empty database returns `[]`.

### `GET /health`

Returns API status, whether a key is configured (never the key), the configured model, and upload limits. It does not call Gemini or verify quota.

### Errors

Application errors use `{"detail":{"code":"...","message":"..."}}`. FastAPI's own request-validation errors use its standard `detail` list.

| Status | Meaning |
| --- | --- |
| 400 | Empty, corrupt, mismatched, locked, or over-page-limit file |
| 413 | File/image too large |
| 415 | Unsupported extension |
| 422 | Missing upload, invalid query, unusable receipt, or not one receipt |
| 429 | Gemini quota unavailable or exhausted |
| 502 | Invalid model output or upstream processing/connection failure |
| 503 | Missing key, denied access, unavailable model, storage or provider unavailable |
| 504 | Gemini timeout |

Failed extraction and validation do not create a receipt record. Incomplete but usable receipts can be saved with warnings. A client timeout can occur after the backend saves a record; inspect history before retrying.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Empty | Backend credential |
| `GEMINI_MODEL` | See [.env.example](.env.example) | Explicit model selection |
| `BACKEND_URL` | `http://127.0.0.1:8000` | Streamlit's API target |
| `DATABASE_PATH` | `data/receipts.db` | Relative to the project root, or an absolute path |
| `MAX_UPLOAD_MB` | `10` | Input and prepared-image size limit |
| `MAX_PDF_PAGES` | `5` | Pages of one receipt per PDF |
| `GEMINI_TIMEOUT_SECONDS` | `40` | Timeout per provider attempt |

There is at most one additional attempt for transient 5xx provider failures, with a short delay. Quota and authentication errors are not retried. The frontend timeout allows both attempts. If you raise `MAX_UPLOAD_MB`, also update `server.maxUploadSize` in [.streamlit/config.toml](.streamlit/config.toml).

## Validation

Automated tests use mocked Gemini responses; they consume no API quota:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ty check backend frontend streamlit_app.py
```

The tests cover all supported formats, multi-page PDFs, invalid input, exact decimal handling, optional fields, provider errors, database persistence after restart, and UI reruns without repeated extraction.

Five synthetic receipts cover explicit tax, absent tax/tip, a tip, a negative discount, and a two-page receipt. Ground truth lives in [samples/expected.json](samples/expected.json). Regenerate them with:

```powershell
.\.venv\Scripts\python.exe -m scripts.generate_samples
```

With the API running, perform a live check:

```powershell
.\.venv\Scripts\python.exe -m scripts.check_live
```

This makes up to five actual extraction requests and saves successful records in the running app's database. It writes [docs/live-validation.json](docs/live-validation.json), comparing seven field groups per sample. This is a small integration check, **not a representative real-world accuracy benchmark**. See [validation notes](docs/validation.md) for the recorded run and limitations.

## Limitations and design choices

- Internet, a valid free-tier key, and available model quota are required. No offline OCR fallback is included.
- Poor scans, handwriting, complex layouts, and ambiguous dates/currencies can cause errors. Schema validation confirms shape, not factual correctness.
- Arithmetic checks accept both tax-inclusive and tax-exclusive item totals. Mismatches generate warnings and never rewrite extracted values.
- One receipt per file, at most 5 PDF pages and 10 MB by default; images are limited to 25 megapixels. Original files are not retained permanently.
- Repeat inference is prevented for the last successful upload in a browser session. Independent API calls/new sessions can create duplicates; there is no global idempotency system.
- Local single-user demo: no authentication, production hosting, background queue, or editable records. Keep both services bound to localhost.

## Part 2 — Multi-Agent Expense Dispatcher (LangGraph)

The application also includes a sequential LangGraph workflow (`backend/dispatcher/`) with human-in-the-loop approval and SQLite checkpointing (`data/checkpoints.db`):

1. **Agent 1 (`Expense Analyzer`)**: Loads selected receipts from SQLite, categorizes them with Gemini (`langchain-google-genai`), and aggregates category/currency totals using Python `Decimal`.
2. **Agent 2 (`Report Generator`)**: Drafts a formal corporate expense summary in Markdown and HTML-escaped tables.
3. **Agent 3 (`Recipient Manager`)**: Parses and validates `.xlsx` recipient rows using `openpyxl`.
4. **Human Approval Gate (`interrupt()`)**: Pauses execution for review in the Streamlit **Expense dispatcher** tab (**Approve & Send** vs. **Send to Review**).
5. **Agent 4 (`Email Dispatcher`) & Execution Log**: Dispatches via Gmail/SMTP (or safe **Dry run** mode by default via `DISPATCH_DRY_RUN=true`) and records per-recipient `Sent` / `Failed` / `Pending` outcomes in SQLite (`POST /dispatch/start`, `POST /dispatch/{run_id}/decision`, `GET /dispatch/runs`).

For the interview, start with [the walkthrough](docs/walkthrough.md).

## Submission

Push the source, requirements, sample receipts, tests, and documentation to your own public GitHub repository. Exclude `.env`, `.venv`, the local database, and private receipts. Review the files before publishing. The original assessment PDF is not needed for running the app. Repository publishing and emailing the submission are separate user actions.

