"""Exercise the running API on synthetic receipts and compare with known values.

This sends five real Gemini requests and writes five records through the API.
Run explicitly: python -m scripts.check_live
"""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]


def same_money(actual, expected):
    if actual is None or expected is None:
        return actual is expected
    return Decimal(str(actual)) == Decimal(str(expected))


def compare(actual, expected):
    checks = {
        key: actual.get(key) == expected[key] for key in ["merchant_name", "date", "currency"]
    }
    checks.update(
        {key: same_money(actual.get(key), expected[key]) for key in ["total_amount", "tax", "tip"]}
    )
    actual_items = actual.get("line_items", [])
    checks["line_items"] = len(actual_items) == len(expected["line_items"]) and all(
        found["name"].casefold() == wanted["name"].casefold()
        and same_money(found["price"], wanted["price"])
        for found, wanted in zip(actual_items, expected["line_items"])
    )
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    expected = json.loads((ROOT / "samples" / "expected.json").read_text())[: args.limit]
    health = requests.get(f"{args.url}/health", timeout=10).json()
    results = []
    for sample in expected:
        path = ROOT / "samples" / sample["filename"]
        with path.open("rb") as handle:
            response = requests.post(
                f"{args.url}/upload", files={"file": (path.name, handle)}, timeout=120
            )
        payload = response.json()
        entry = {"filename": path.name, "status": response.status_code}
        if response.ok:
            entry["checks"] = compare(payload["extracted_json"], sample)
            entry["extracted"] = payload["extracted_json"]
            print(path.name, entry["checks"])
        else:
            entry["error"] = payload
            print(path.name, response.status_code, payload)
        results.append(entry)
        if response.status_code in {429, 503}:
            break  # Don't repeatedly consume unavailable quota or retry configuration errors.
    report = {
        "checked_at": datetime.now(UTC).isoformat(),
        "model": health["model"],
        "scope": "Synthetic fixtures only; not a real-world accuracy benchmark.",
        "results": results,
    }
    output = ROOT / "docs" / "live-validation.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Saved docs/live-validation.json")
    return (
        0
        if len(results) == len(expected)
        and all(item["status"] == 201 and all(item["checks"].values()) for item in results)
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
