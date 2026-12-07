"""Export and verify an immutable partner panel from the published Gold release."""

import argparse
import csv
import hashlib
import io
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
FIELDS = ("commodity_code", "partner_m49_code", "partner_name", "calendar_year",
          "trade_value_usd", "trade_quantity_tonnes", "record_source_code",
          "observation_set_id", "trade_partner_key", "trade_flow_code",
          "statistical_scope_code", "reporter_m49_code", "partner_country_type",
          "valuation_basis_code")
POINTER_SQL = ("SELECT active_gold_batch_id,generation FROM "
               "iceberg.gold_meta.publication_pointer WHERE pointer_id='gold'")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def query(sql, trino_url=None):
    url = trino_url or os.environ.get("ML_TRINO_URL", "http://127.0.0.1:8082/v1/statement")
    headers = {"X-Trino-User": "ml-market-risk", "X-Trino-Catalog": "iceberg"}
    request = Request(url, data=sql.encode(), headers=headers)
    rows, columns = [], None
    for _ in range(10000):
        with urlopen(request, timeout=90) as response:
            page = json.load(response)
        if page.get("error"):
            raise RuntimeError(page["error"]["message"])
        if page.get("columns"):
            columns = [c["name"] for c in page["columns"]]
        rows.extend(page.get("data", []))
        if not page.get("nextUri"):
            if columns is None:
                raise RuntimeError("Trino returned no result columns")
            return [dict(zip(columns, row)) for row in rows]
        request = Request(page["nextUri"], headers=headers)
    raise RuntimeError("Trino pagination did not finish")


def validate_input(frame, protocol, allow_nonpositive=False):
    if frame.empty or set(FIELDS) - set(frame.columns):
        raise ValueError("Empty input or missing required input columns")
    if frame[list(FIELDS)].isna().any().any():
        raise ValueError("Null in required partner input")
    if frame.duplicated(["commodity_code", "partner_m49_code", "calendar_year"]).any():
        raise ValueError("Duplicate commodity-partner-year input grain")
    if not frame["commodity_code"].isin(protocol["source_map"]).all():
        raise ValueError("Unknown commodity")
    expected = frame["commodity_code"].map(protocol["source_map"])
    if not frame["record_source_code"].eq(expected).all():
        raise ValueError("Source/commodity mismatch")
    checks = {"reporter_m49_code": protocol["reporter_m49"],
              "trade_flow_code": protocol["flow"],
              "statistical_scope_code": protocol["scope"],
              "partner_country_type": "COUNTRY",
              "valuation_basis_code": "AS_PUBLISHED"}
    for field, value in checks.items():
        if not frame[field].astype(str).eq(value).all():
            raise ValueError(f"Invalid {field}")
    if not frame["partner_m49_code"].astype(str).str.fullmatch(r"\d{1,3}").all():
        raise ValueError("Invalid M49 partner code")
    years = pd.to_numeric(frame["calendar_year"], errors="coerce")
    if years.isna().any() or not years.between(1900, 2100).all():
        raise ValueError("Invalid calendar year")
    for field in ("trade_value_usd", "trade_quantity_tonnes"):
        values = pd.to_numeric(frame[field], errors="coerce")
        if values.isna().any() or (not allow_nonpositive and not values.gt(0).all()):
            raise ValueError(f"Invalid positive measure: {field}")
    for field in ("trade_partner_key", "observation_set_id"):
        if frame[field].astype(str).str.len().eq(0).any():
            raise ValueError(f"Missing lineage: {field}")


def verify_pointer(before, after):
    if before != after or len(before) != 1:
        raise RuntimeError("Gold publication pointer moved during export")


def raw_audit_sql(sql):
    clause = "AND f.trade_value_usd > 0 AND f.trade_quantity_tonnes > 0"
    if sql.count(clause) != 1:
        raise RuntimeError("Expected one positive-measure filter in source SQL")
    return sql.replace(clause, "")


def _write_source_audit(target_dir, rows, protocol, sql, batch, pointer_generation):
    raw = pd.DataFrame(rows, columns=FIELDS)
    validate_input(raw, protocol, allow_nonpositive=True)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    content = output.getvalue().encode("utf-8")
    digest = sha(content)
    csv_path = target_dir / "source_audit.csv"
    manifest_path = target_dir / "source_audit_manifest.json"
    if csv_path.exists() or manifest_path.exists():
        if not csv_path.exists() or not manifest_path.exists():
            raise RuntimeError("Incomplete source audit sidecar")
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (sha(csv_path.read_bytes()) != digest or old.get("csv_sha256") != digest or
                old.get("sql_sha256") != sha(sql.encode()) or
                old.get("gold_batch_id") != batch or
                old.get("gold_pointer_generation") != pointer_generation):
            raise RuntimeError("Source audit changed; refuse overwrite")
        return
    manifest = {"gold_batch_id": batch, "gold_pointer_generation": pointer_generation,
                "csv_sha256": digest, "sql_sha256": sha(sql.encode()),
                "row_count": len(raw),
                "created_at_utc": datetime.now(timezone.utc).isoformat()}
    temp = target_dir / ".source_audit.csv.tmp"
    temp.write_bytes(content)
    temp.replace(csv_path)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")


def load_source_audit(batch_id, directory=None):
    from .panel import load_protocol
    root = Path(directory) if directory else ROOT / "data" / "export_market_risk" / batch_id
    manifest = json.loads((root / "source_audit_manifest.json").read_text(encoding="utf-8"))
    if manifest["gold_batch_id"] != batch_id:
        raise ValueError("Source audit batch mismatch")
    content = (root / "source_audit.csv").read_bytes()
    if sha(content) != manifest["csv_sha256"]:
        raise ValueError("Source audit CSV digest mismatch")
    raw = pd.read_csv(io.BytesIO(content), dtype={"partner_m49_code": str,
                                                  "reporter_m49_code": str})
    validate_input(raw, load_protocol(), allow_nonpositive=True)
    return raw, manifest


def export_input(batch_id=None, trino_url=None, query_fn=None, directory=None):
    from .panel import load_protocol
    protocol = load_protocol()
    execute = query_fn or (lambda sql: query(sql, trino_url))
    before = execute(POINTER_SQL)
    if len(before) != 1:
        raise RuntimeError("Expected exactly one Gold publication pointer")
    batch = before[0]["active_gold_batch_id"]
    if not re.fullmatch(r"gold-[a-z0-9_-]+", batch):
        raise RuntimeError("Unsafe Gold batch ID")
    if batch_id and batch_id != batch:
        raise RuntimeError("Requested batch is not the active published Gold batch")
    registry = execute("SELECT source_namespace,status,output_snapshots_json FROM "
                       "iceberg.gold_meta.release_registry WHERE gold_batch_id='" + batch + "'")
    if len(registry) != 1 or registry[0]["status"] != "PUBLISHED":
        raise RuntimeError("Gold release is not PUBLISHED")
    snapshots = json.loads(registry[0]["output_snapshots_json"] or "{}")
    if not snapshots:
        raise RuntimeError("Gold release has no pinned table snapshots")
    sql = (HERE / "export_partner_input.sql").read_text(encoding="utf-8")
    rows = execute(sql)
    audit_sql = raw_audit_sql(sql)
    audit_rows = execute(audit_sql)
    frame = pd.DataFrame(rows, columns=FIELDS)
    validate_input(frame, protocol)
    raw = pd.DataFrame(audit_rows, columns=FIELDS)
    validate_input(raw, protocol, allow_nonpositive=True)
    positive = raw[(raw.trade_value_usd.astype(float) > 0) &
                   (raw.trade_quantity_tonnes.astype(float) > 0)]
    grain = ["commodity_code", "partner_m49_code", "calendar_year"]
    if len(positive) != len(frame) or set(map(tuple, positive[grain].to_numpy())) != set(
            map(tuple, frame[grain].to_numpy())):
        raise RuntimeError("Raw source audit does not reconcile to retained input")
    verify_pointer(before, execute(POINTER_SQL))
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    content = output.getvalue().encode("utf-8")
    digest = sha(content)
    target_dir = Path(directory) if directory else ROOT / "data" / "export_market_risk" / batch
    target_dir.mkdir(parents=True, exist_ok=True)
    _write_source_audit(target_dir, audit_rows, protocol, audit_sql,
                        batch, before[0]["generation"])
    csv_path, manifest_path = target_dir / "partner_trade.csv", target_dir / "manifest.json"
    if csv_path.exists() or manifest_path.exists():
        if not csv_path.exists() or not manifest_path.exists():
            raise RuntimeError("Incomplete existing immutable input")
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (sha(csv_path.read_bytes()) != digest or old.get("csv_sha256") != digest or
                old.get("sql_sha256") != sha(sql.encode())):
            raise RuntimeError("Published batch input changed; refuse overwrite")
        return csv_path
    counts = frame.groupby(["commodity_code", "calendar_year"]).size()
    manifest = {
        "gold_batch_id": batch, "gold_pointer_generation": before[0]["generation"],
        "gold_candidate_namespace": registry[0]["source_namespace"],
        "gold_output_snapshots": snapshots,
        "sql_sha256": sha(sql.encode()), "csv_sha256": digest,
        "protocol_sha256": sha((HERE / "protocol.json").read_bytes()),
        "row_count": len(frame), "min_year": int(frame.calendar_year.min()),
        "max_year": int(frame.calendar_year.max()),
        "counts_by_commodity_year": {f"{c}:{y}": int(n) for (c, y), n in counts.items()},
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "availability_note": "Historical source publication timestamps are unverified; historical backtest only"
    }
    temp = target_dir / ".partner_trade.csv.tmp"
    temp.write_bytes(content)
    temp.replace(csv_path)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return csv_path


def load_input(batch_id=None, directory=None):
    from .panel import load_protocol
    root = Path(directory) if directory else ROOT / "data" / "export_market_risk"
    if batch_id is None:
        raise ValueError("Pass an explicit Gold batch ID for reproducibility")
    path = root / batch_id
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    if manifest["gold_batch_id"] != batch_id:
        raise ValueError("Input manifest batch mismatch")
    content = (path / "partner_trade.csv").read_bytes()
    if sha(content) != manifest["csv_sha256"]:
        raise ValueError("Input CSV digest mismatch")
    # The input source contract is locked by SQL hash and row validation.
    # A model-only protocol revision must create a new output run, not rewrite input.
    frame = pd.read_csv(io.BytesIO(content), dtype={"partner_m49_code": str,
                                                    "reporter_m49_code": str})
    validate_input(frame, load_protocol())
    return frame, manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-id")
    args = parser.parse_args()
    print(export_input(args.batch_id))
