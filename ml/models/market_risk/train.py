"""Build immutable, historical experimental artifacts from one pinned Gold input."""

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .input import HERE, load_input, load_source_audit
from .models import fit_and_evaluate, rolling_diagnostics
from .panel import (build_panel, build_population_audit, load_protocol,
                    split_panel, summarize_population)
from .watchlist import build_monitoring_universe, build_stress, build_watchlist


ARTIFACTS = ("population_audit.csv", "exploratory_predictions.csv",
             "market_monitoring_universe.csv", "market_watchlist.csv",
             "stress_test.csv", "feature_manifest.json",
             "model_governance.json")


def code_digest():
    names = ("input.py", "panel.py", "models.py", "watchlist.py", "train.py",
             "export_partner_input.sql")
    return hashlib.sha256(b"".join((HERE / name).read_bytes() for name in names)).hexdigest()


def _json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8")


def _verify_existing(path, expected):
    metrics = json.loads((path / "metrics.json").read_text(encoding="utf-8"))
    if any(metrics.get(key) != value for key, value in expected.items()):
        raise RuntimeError("Existing model run has different input, protocol or code")
    if set(metrics.get("artifact_sha256", {})) != set(ARTIFACTS):
        raise RuntimeError("Existing model run lacks complete artifact checksums")
    for name, digest in metrics["artifact_sha256"].items():
        artifact = path / name
        if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"Existing model artifact changed: {name}")
    return metrics


def run(batch_id, output_dir=None, input_dir=None):
    if not re.fullmatch(r"gold-[a-z0-9_-]+", batch_id):
        raise ValueError("Unsafe Gold batch ID")
    protocol = load_protocol()
    frame, source = load_input(batch_id, directory=input_dir)
    audit_directory = Path(input_dir) / batch_id if input_dir else None
    raw, audit_source = load_source_audit(batch_id, directory=audit_directory)
    panel = build_panel(frame, protocol)
    audit = build_population_audit(panel, raw, protocol)
    population = summarize_population(audit, protocol)
    if population["overall"]["input_rows_retained"] != source["row_count"]:
        raise ValueError("Population audit differs from immutable input manifest")
    splits = split_panel(panel, protocol)
    result = fit_and_evaluate(splits, protocol)
    rolling = rolling_diagnostics(panel, protocol)
    protocol_sha = hashlib.sha256((HERE / "protocol.json").read_bytes()).hexdigest()
    code_sha = code_digest()
    expected = {"gold_batch_id": batch_id, "input_sha256": source["csv_sha256"],
                "source_audit_sha256": audit_source["csv_sha256"],
                "protocol_sha256": protocol_sha, "code_sha256": code_sha}
    for key, value in expected.items():
        audit[key] = value
    target = (Path(output_dir) if output_dir else
              HERE / "outputs" / "runs" / batch_id / f"{protocol_sha[:12]}-{code_sha[:12]}")
    if target.exists():
        return target, _verify_existing(target, expected)
    lineage = {"gold_batch_id": batch_id, "input_sha256": source["csv_sha256"],
               "protocol_sha256": protocol_sha}
    universe = build_monitoring_universe(panel, protocol, lineage)
    watch = build_watchlist(universe, protocol)
    universe["code_sha256"] = code_sha
    watch["code_sha256"] = code_sha
    stress = build_stress(watch, protocol)
    stress["code_sha256"] = code_sha
    predictions = result.predictions.copy()
    for key, value in expected.items():
        predictions[key] = value
    created = datetime.now(timezone.utc).isoformat()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".market-risk-", dir=target.parent) as temporary:
        staging = Path(temporary)
        audit.to_csv(staging / "population_audit.csv", index=False, float_format="%.10g")
        predictions.to_csv(staging / "exploratory_predictions.csv", index=False,
                           float_format="%.10g")
        universe.to_csv(staging / "market_monitoring_universe.csv", index=False,
                        float_format="%.10g")
        watch.to_csv(staging / "market_watchlist.csv", index=False, float_format="%.10g")
        stress.to_csv(staging / "stress_test.csv", index=False, float_format="%.10g")
        governance = {
            "gold_batch_id": batch_id,
            "candidate_selection_status": result.metrics["candidate_selection_status"],
            "selected_model": result.metrics["selected_model"],
            "operational_approval_status": result.metrics["operational_approval_status"],
            "data_sufficiency_status": result.metrics["data_sufficiency_status"],
            "reason": ("Validation has fewer than 10 positive events; no ML champion or alert"
                       if result.metrics["selected_model"] is None else
                       "Research selection is not operational approval"),
            "disclosures": [
                "reconstructed_historical_backtest", "historical data ends in 2023",
                "not current forecast", "not causal", "not approved for operational alerting",
                "UNOBSERVED is insufficient source coverage, not a safe outcome",
                "stress scenarios are hypothetical exposure, not predicted damage",
                "partner replacement capacity is not established",
            ],
        }
        _json(staging / "model_governance.json", governance)
        feature_manifest = {**expected, "created_at_utc": created,
                            "feature_names": protocol["feature_names"],
                            "feature_cutoff": "origin_year t or earlier only",
                            "target_horizon_years": protocol["horizon_years"],
                            "split_origin_years": protocol["splits"],
                            "stage_definitions": population["stage_definitions"],
                            "source_sql_sha256": source["sql_sha256"],
                            "source_gold_snapshots": source["gold_output_snapshots"],
                            "latest_observed_origin_year": int(universe.origin_year.max()),
                            "monitoring_universe_rule": protocol["structural_monitor"],
                            "watchlist_selection_policy": watch.selection_policy.iloc[0]}
        _json(staging / "feature_manifest.json", feature_manifest)
        metrics = {**expected, **result.metrics,
                   "created_at_utc": created,
                   "source_scope": {"reporter_m49": protocol["reporter_m49"],
                                    "flow": protocol["flow"], "scope": protocol["scope"],
                                    "period": "YEAR", "partner_type": "COUNTRY",
                                    "source_map": protocol["source_map"]},
                   "gold_pointer_generation": source["gold_pointer_generation"],
                   "gold_output_snapshots": source["gold_output_snapshots"],
                   "source_years": [source["min_year"], source["max_year"]],
                   "latest_data_year": source["max_year"],
                   "population_accounting": population,
                   "split_origin_years": protocol["splits"],
                   "rolling_origin_diagnostics": rolling,
                   "monitoring_universe_rows": len(universe),
                   "monitoring_universe_by_commodity": universe.commodity_code.value_counts().sort_index().to_dict(),
                   "watchlist_rows": len(watch),
                   "watchlist_by_commodity": watch.commodity_code.value_counts().sort_index().to_dict(),
                   "latest_observed_origin_year": int(universe.origin_year.max()),
                   "stress_test_rows": len(stress),
                   "exploratory_prediction_rows": len(predictions),
                   "historical_not_current_forecast": True,
                   "not_approved_for_alerting": True,
                   "no_ml_alert_artifact": True,
                   "disclosures": governance["disclosures"]}
        metrics["artifact_sha256"] = {
            name: hashlib.sha256((staging / name).read_bytes()).hexdigest()
            for name in ARTIFACTS}
        _json(staging / "metrics.json", metrics)
        os.rename(staging, target)
    return target, metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-id", required=True)
    args = parser.parse_args()
    path, metrics = run(args.batch_id)
    print(path, metrics["candidate_selection_status"],
          metrics["operational_approval_status"], "watchlist", metrics["watchlist_rows"])
