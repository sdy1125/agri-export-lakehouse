"""Export one immutable, shared Robusta price input from published Gold.

Run from repository root: python3 ml/shared/prepare_price_input.py
Only reads Trino and writes under ml/data/robusta_world/. No model is trained.
"""

import csv
import hashlib
import io
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
SQL_FILE = ROOT / "shared" / "price_input.sql"
TRINO_URL = os.environ.get("ML_TRINO_URL", "http://127.0.0.1:8082/v1/statement")
SERIES = "PINK:coffee_robusta_price:MONTH:USD/KG"
FIELDS = ("period_code", "y_usd_per_kg", "price_key", "observation_set_id",
          "record_source_code", "series_code", "market_scope", "price_type",
          "native_currency_code", "native_unit_code", "frequency_code")


def query(sql):
    headers = {"X-Trino-User": "ml-price-input", "X-Trino-Catalog": "iceberg"}
    request = Request(TRINO_URL, data=sql.encode("utf-8"), headers=headers)
    rows = []
    columns = None
    for _ in range(10000):
        with urlopen(request, timeout=60) as response:
            page = json.load(response)
        if page.get("error"):
            raise RuntimeError(page["error"]["message"])
        if page.get("columns"):
            columns = [column["name"] for column in page["columns"]]
        rows.extend(page.get("data", []))
        if not page.get("nextUri"):
            return [dict(zip(columns, values)) for values in rows]
        request = Request(page["nextUri"], headers=headers)
    raise RuntimeError("Trino result pagination did not finish")


def month_number(code):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", code):
        raise ValueError(f"Invalid month: {code}")
    year, month = map(int, code.split("-"))
    return year * 12 + month - 1


def validate(rows):
    if not rows:
        raise ValueError("Published Gold contains no eligible Robusta price")
    seen = set()
    previous = None
    for row in rows:
        period = row["period_code"]
        current = month_number(period)
        if period in seen or (previous is not None and current != previous + 1):
            raise ValueError(f"Duplicate, missing or unordered month near {period}")
        seen.add(period)
        previous = current
        if (row["series_code"] != SERIES or row["market_scope"] != "GLOBAL"
                or row["price_type"] != "WORLD"
                or row["native_currency_code"] != "USD"
                or (row["native_unit_code"] or "").lower() != "usd/kg"
                or row["frequency_code"] != "MONTH"
                or row["record_source_code"] != "world_bank_pink_sheet"
                or not row["price_key"] or not row["observation_set_id"]
                or row["y_usd_per_kg"] is None
                or float(row["y_usd_per_kg"]) <= 0):
            raise ValueError(f"Invalid Robusta row at {period}")


def main():
    pointer_sql = ("SELECT active_gold_batch_id, generation FROM "
                   "iceberg.gold_meta.publication_pointer WHERE pointer_id='gold'")
    before = query(pointer_sql)
    if len(before) != 1:
        raise RuntimeError("Expected one published Gold pointer")
    batch = before[0]["active_gold_batch_id"]
    if not re.fullmatch(r"gold-[a-z0-9_-]+", batch):
        raise RuntimeError("Unsafe Gold batch identifier")
    registry = query("SELECT source_namespace, status, output_snapshots_json "
                     "FROM iceberg.gold_meta.release_registry "
                     f"WHERE gold_batch_id='{batch}'")
    if len(registry) != 1 or registry[0]["status"] != "PUBLISHED":
        raise RuntimeError("Gold batch lacks a published registry entry")
    sql = SQL_FILE.read_text(encoding="utf-8")
    rows = query(sql)
    validate(rows)
    after = query(pointer_sql)
    if after != before:
        raise RuntimeError("Gold pointer changed while exporting; retry")

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    content = output.getvalue().encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()
    directory = ROOT / "data" / "robusta_world" / batch
    directory.mkdir(parents=True, exist_ok=True)
    csv_path = directory / "price_monthly.csv"
    manifest_path = directory / "manifest.json"
    if csv_path.exists():
        if hashlib.sha256(csv_path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Existing batch input differs; do not overwrite it")
        if not manifest_path.exists():
            raise RuntimeError("Existing batch input has no manifest")
        print(f"UNCHANGED {csv_path} ({len(rows)} months, sha256={digest})")
        return batch
    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "gold_batch_id": batch,
        "gold_pointer_generation": before[0]["generation"],
        "gold_candidate_namespace": registry[0]["source_namespace"],
        "gold_output_snapshots": json.loads(registry[0]["output_snapshots_json"]),
        "sql_sha256": hashlib.sha256(sql.encode("utf-8")).hexdigest(),
        "csv_sha256": digest,
        "series_code": SERIES,
        "label": "price_amount_native",
        "unit": "USD/kg",
        "row_count": len(rows),
        "first_period": rows[0]["period_code"],
        "last_period": rows[-1]["period_code"],
        "availability_note": "Historical source publication timestamps are not verified",
    }
    csv_path.write_bytes(content)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print(f"CREATED {csv_path} ({len(rows)} months, sha256={digest})")
    return batch


if __name__ == "__main__":
    main()
