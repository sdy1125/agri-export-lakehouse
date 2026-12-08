"""Publish one explicit, immutable ML run into append-only Iceberg research tables.

No model fitting or Gold mutation occurs here.  Trino is the sole SQL writer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib import request

import numpy as np
import pandas as pd
from sklearn.metrics import precision_recall_curve

from .input import FIELDS, ROOT as ML_ROOT, validate_input
from .panel import load_protocol
from .train import ARTIFACTS


HERE = Path(__file__).resolve().parent
OUTPUT_ROOT = HERE / "outputs" / "runs"
SCHEMA = "iceberg.ml_research"
NAMES = (
    "market_risk_runs", "market_risk_population_summary",
    "market_risk_model_scorecards", "market_risk_monitoring_universe",
    "market_risk_watchlist", "market_risk_stress_scenarios",
    "market_risk_exploratory_predictions", "market_risk_concentration_trend",
    "market_risk_precision_recall_curve", "market_risk_score_distribution",
)
LINEAGE = ("gold_batch_id", "input_sha256", "protocol_sha256", "code_sha256")
PREDICTION_MODELS = {
    "business_rule_baseline", "logistic_C_0.1", "logistic_C_1.0",
    "xgboost_depth_2", "xgboost_depth_3",
}
GRAINS = {
    "market_risk_runs": ("run_id",),
    "market_risk_population_summary": ("run_id", "scope_type", "commodity_code", "metric_name"),
    "market_risk_model_scorecards": ("run_id", "model_id", "split_name", "metric_name"),
    "market_risk_monitoring_universe": ("run_id", "commodity_code", "partner_m49_code", "origin_year"),
    "market_risk_watchlist": ("run_id", "commodity_code", "partner_m49_code", "origin_year"),
    "market_risk_stress_scenarios": ("run_id", "commodity_code", "partner_m49_code", "origin_year", "reduction_fraction"),
    "market_risk_exploratory_predictions": ("run_id", "model_id", "commodity_code", "partner_m49_code", "origin_year"),
    "market_risk_concentration_trend": ("run_id", "commodity_code", "calendar_year"),
    "market_risk_precision_recall_curve": ("run_id", "model_id", "point_index"),
    "market_risk_score_distribution": ("run_id", "model_id", "score_bin_index", "market_share_loss"),
}
NUMERIC_DOUBLE = {
    "trade_value_usd", "trade_quantity_tonnes", "unit_value_usd_per_tonne",
    "value_share", "cr1", "cr5", "hhi", "value_change_1y",
    "value_change_2y", "quantity_change_1y", "quantity_change_2y",
    "unit_value_change_1y", "unit_value_change_2y", "share_change_1y",
    "share_change_2y", "share_cv_3y", "unit_value_cv_3y",
    "exposure_value_usd", "exposure_share",
    "exposure_value_percentile_within_commodity", "hhi_percentile_within_commodity",
    "dependency_component", "deterioration_component", "volatility_component",
    "structural_watch_score", "priority_rank_global_normalized",
    "reduction_fraction", "scenario_exposure_usd", "exploratory_model_score",
    "score_bin_start", "score_bin_end", "precision", "recall",
    "score_threshold", "metric_value",
}
NUMERIC_BIGINT = {
    "origin_year", "target_year", "calendar_year", "partner_rank", "partner_count",
    "consecutive_years_present", "priority_rank_within_commodity",
    "latest_observed_origin_year", "market_share_loss", "metric_value_int",
    "point_index", "score_bin_index", "row_count", "latest_data_year",
    "validation_positive_support", "minimum_validation_positives",
    "monitoring_universe_rows", "watchlist_rows", "stress_test_rows",
    "exploratory_prediction_rows", "gold_pointer_generation",
    "fact_trade_partner_snapshot_id",
}
BOOLEAN = {"not_a_forecast", "not_approved_for_alerting", "not_expected_loss"}
ARTIFACT_CSV = {
    "market_risk_monitoring_universe": "market_monitoring_universe.csv",
    "market_risk_watchlist": "market_watchlist.csv",
    "market_risk_stress_scenarios": "stress_test.csv",
    "market_risk_exploratory_predictions": "exploratory_predictions.csv",
}
FORBIDDEN_COLUMNS = {"alert", "flagged", "predicted_loss", "expected_loss_usd",
                     "risk_probability", "high_risk"}


@dataclass(frozen=True)
class Bundle:
    run_dir: Path
    run_id: str
    metrics: dict
    manifest: dict
    governance: dict
    input_frame: pd.DataFrame
    artifacts: dict[str, pd.DataFrame]
    artifact_digest: str


def resolve_run_dir(value, root=None):
    if not value:
        raise ValueError("--run-dir is required; pass an existing directory under ml/models/market_risk/outputs/runs/")
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = HERE.parents[2] / path
    path = path.resolve()
    base = Path(root if root is not None else OUTPUT_ROOT).resolve()
    try:
        relative = path.relative_to(base)
    except ValueError as exc:
        raise ValueError("--run-dir must be under ml/models/market_risk/outputs/runs/") from exc
    if len(relative.parts) != 2 or not path.is_dir():
        raise ValueError("--run-dir must be an existing <gold-batch>/<version> directory")
    return path


def _json(path):
    if not path.is_file():
        raise ValueError(f"Missing required artifact: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _csv(path):
    if not path.is_file():
        raise ValueError(f"Missing required artifact: {path}")
    frame = pd.read_csv(path, dtype={"partner_m49_code": str,
                                    "reporter_m49_code": str}, low_memory=False)
    if frame.columns.duplicated().any() or frame.empty:
        raise ValueError(f"Empty or duplicate-column artifact: {path.name}")
    return frame


def _require_grain(frame, columns, name):
    if set(columns) - set(frame.columns):
        raise ValueError(f"{name} missing grain columns")
    nullable = {"commodity_code"} if name == "market_risk_population_summary" else set()
    required = [column for column in columns if column not in nullable]
    if frame[required].isna().any().any() or frame.duplicated(list(columns)).any():
        raise ValueError(f"{name} has null or duplicate grain")


def _require_lineage(frame, metrics, name):
    for key in LINEAGE:
        if key not in frame or not frame[key].astype(str).eq(str(metrics[key])).all():
            raise ValueError(f"{name} lineage mismatch: {key}")


def load_bundle(run_dir):
    path = resolve_run_dir(run_dir)
    metrics = _json(path / "metrics.json")
    manifest = _json(path / "feature_manifest.json")
    governance = _json(path / "model_governance.json")
    if _sha(HERE / "protocol.json") != metrics.get("protocol_sha256"):
        raise ValueError("Current protocol bytes differ from pinned run protocol")
    for key in LINEAGE:
        if key != "gold_batch_id" and not re.fullmatch(r"[0-9a-f]{64}", str(metrics[key])):
            raise ValueError(f"Invalid {key}")
        if manifest.get(key) != metrics[key]:
            raise ValueError(f"Manifest lineage mismatch: {key}")
    batch = str(metrics["gold_batch_id"])
    if not re.fullmatch(r"gold-[a-z0-9_-]+", batch) or path.parent.name != batch:
        raise ValueError("Gold batch and --run-dir mismatch")
    if path.name != f"{metrics['protocol_sha256'][:12]}-{metrics['code_sha256'][:12]}":
        raise ValueError("Run directory version does not match protocol/code hashes")
    if governance.get("gold_batch_id") != batch:
        raise ValueError("Governance Gold batch mismatch")
    for key in ("candidate_selection_status", "selected_model", "operational_approval_status",
                "data_sufficiency_status"):
        if governance.get(key) != metrics.get(key):
            raise ValueError(f"Governance status mismatch: {key}")
    if metrics["operational_approval_status"] == "DO_NOT_DEPLOY" and metrics["selected_model"] is not None:
        raise ValueError("DO_NOT_DEPLOY run cannot claim an operational champion")
    if (metrics["validation_positive_support"] < metrics["minimum_validation_positives"] and
            (metrics["candidate_selection_status"] != "DATA_INSUFFICIENT_FOR_MODEL_SELECTION" or
             metrics["selected_model"] is not None)):
        raise ValueError("Validation support gate violated")
    if set(metrics.get("artifact_sha256", {})) != set(ARTIFACTS):
        raise ValueError("Artifact manifest must contain exactly seven train artifacts")
    for name, digest in metrics["artifact_sha256"].items():
        file = path / name
        if not file.is_file() or _sha(file) != digest:
            raise ValueError(f"Artifact SHA-256 mismatch: {name}")
    artifact_digest = hashlib.sha256(json.dumps(
        metrics["artifact_sha256"], sort_keys=True).encode()).hexdigest()
    source_dir = ML_ROOT / "data" / "export_market_risk" / batch
    source_manifest = _json(source_dir / "manifest.json")
    audit_manifest = _json(source_dir / "source_audit_manifest.json")
    input_file = source_dir / "partner_trade.csv"
    if (not input_file.is_file() or _sha(input_file) != metrics["input_sha256"] or
            source_manifest.get("csv_sha256") != metrics["input_sha256"] or
            source_manifest.get("gold_batch_id") != batch):
        raise ValueError("Immutable input hash or Gold batch mismatch")
    if (source_manifest.get("gold_output_snapshots") != metrics.get("gold_output_snapshots") or
            source_manifest.get("gold_pointer_generation") != metrics.get("gold_pointer_generation")):
        raise ValueError("Pinned Gold snapshot or pointer generation mismatch")
    input_frame = _csv(input_file)
    if tuple(input_frame.columns) != FIELDS:
        raise ValueError("Immutable input columns differ from export contract")
    validate_input(input_frame, load_protocol())
    if len(input_frame) != source_manifest.get("row_count"):
        raise ValueError("Immutable input row count mismatch")
    audit_file = source_dir / "source_audit.csv"
    if (not audit_file.is_file() or _sha(audit_file) != metrics.get("source_audit_sha256") or
            audit_manifest.get("csv_sha256") != metrics.get("source_audit_sha256") or
            audit_manifest.get("gold_batch_id") != batch):
        raise ValueError("Immutable source audit hash or batch mismatch")
    source_audit = _csv(audit_file)
    if tuple(source_audit.columns) != FIELDS:
        raise ValueError("Source audit columns differ from export contract")
    validate_input(source_audit, load_protocol(), allow_nonpositive=True)
    positive = source_audit[(source_audit.trade_value_usd > 0) &
                            (source_audit.trade_quantity_tonnes > 0)]
    identity = ["commodity_code", "partner_m49_code", "calendar_year"]
    if (len(positive) != len(input_frame) or
            set(map(tuple, positive[identity].to_numpy())) !=
            set(map(tuple, input_frame[identity].to_numpy()))):
        raise ValueError("Immutable input does not reconcile with source audit")
    artifacts = {name: _csv(path / name) for name in ARTIFACT_CSV.values()}
    artifacts["population_audit.csv"] = _csv(path / "population_audit.csv")
    for name, frame in artifacts.items():
        if set(frame.columns) != set(CSV_COLUMNS[name]) or len(frame.columns) != len(CSV_COLUMNS[name]):
            raise ValueError(f"Artifact columns differ from contract: {name}")
        if FORBIDDEN_COLUMNS.intersection(frame.columns):
            raise ValueError(f"Forbidden alert/forecast column in {name}")
        _require_lineage(frame, metrics, name)
    _require_grain(input_frame, ("commodity_code", "partner_m49_code", "calendar_year"), "input")
    _require_grain(artifacts["population_audit.csv"],
                   ("commodity_code", "partner_m49_code", "origin_year"), "population")
    for table, name in ARTIFACT_CSV.items():
        _require_grain(artifacts[name], GRAINS[table][1:], name)
    if len(artifacts["population_audit.csv"]) != metrics["population_accounting"]["overall"]["raw_source_rows"]:
        raise ValueError("Population audit count differs from metrics")
    population_keys = artifacts["population_audit.csv"][
        ["commodity_code", "partner_m49_code", "origin_year"]].copy()
    if set(map(tuple, population_keys.to_numpy())) != set(map(tuple, source_audit[
            ["commodity_code", "partner_m49_code", "calendar_year"]].to_numpy())):
        raise ValueError("Population forecast grain differs from source audit")
    expected_counts = {"market_monitoring_universe.csv": "monitoring_universe_rows",
                       "market_watchlist.csv": "watchlist_rows",
                       "stress_test.csv": "stress_test_rows",
                       "exploratory_predictions.csv": "exploratory_prediction_rows"}
    for name, key in expected_counts.items():
        if len(artifacts[name]) != metrics[key]:
            raise ValueError(f"{name} row count differs from metrics")
    watch = artifacts["market_watchlist.csv"]
    if not watch.groupby("commodity_code").size().eq(5).all() or set(watch.commodity_code) != set(load_protocol()["source_map"]):
        raise ValueError("Watchlist must contain five partners per commodity")
    stress = artifacts["stress_test.csv"]
    if (set(stress.reduction_fraction.round(1)) != {0.2, 0.4, 0.6} or
            not stress.not_expected_loss.all() or
            not np.allclose(stress.scenario_exposure_usd,
                            stress.trade_value_usd * stress.reduction_fraction)):
        raise ValueError("Invalid hypothetical stress scenarios")
    predictions = artifacts["exploratory_predictions.csv"]
    if (set(predictions.model_id) != PREDICTION_MODELS or
            not predictions.not_approved_for_alerting.all() or
            not predictions.market_share_loss.isin([0, 1]).all() or
            not predictions.exploratory_model_score.between(0, 1).all()):
        raise ValueError("Exploratory predictions violate model governance")
    for name in ("market_monitoring_universe.csv", "market_watchlist.csv"):
        if not artifacts[name].not_a_forecast.all():
            raise ValueError(f"{name} falsely claims forecast eligibility")
    run_id = f"{batch}--{metrics['protocol_sha256'][:12]}--{metrics['code_sha256'][:12]}"
    return Bundle(path, run_id, metrics, manifest, governance,
                  input_frame, artifacts, artifact_digest)


def derive_concentration(frame):
    data = frame[["commodity_code", "partner_m49_code", "calendar_year",
                  "trade_value_usd"]].copy()
    data["partner_m49_code"] = data.partner_m49_code.astype(str).str.zfill(3)
    data["trade_value_usd"] = pd.to_numeric(data.trade_value_usd)
    if data.trade_value_usd.le(0).any():
        raise ValueError("Concentration requires positive partner value")
    _require_grain(data, ("commodity_code", "partner_m49_code", "calendar_year"), "concentration")
    data = data.sort_values(["commodity_code", "calendar_year", "trade_value_usd", "partner_m49_code"],
                            ascending=[True, True, False, True], kind="stable")
    group = data.groupby(["commodity_code", "calendar_year"], sort=True)
    data["share"] = data.trade_value_usd / group.trade_value_usd.transform("sum")
    data["rank"] = group.cumcount() + 1
    data["top5"] = data.share.where(data["rank"].le(5), 0.0)
    data["square"] = data.share ** 2
    result = data.groupby(["commodity_code", "calendar_year"], sort=True).agg(
        cr1=("share", "max"), cr5=("top5", "sum"), hhi=("square", "sum"),
        partner_count=("partner_m49_code", "size")).reset_index()
    return result


def derive_pr_curve(predictions):
    rows = []
    if set(predictions.model_id) != PREDICTION_MODELS:
        raise ValueError("Precision-recall curve needs all five candidates")
    for model_id, frame in predictions.groupby("model_id", sort=True):
        y = frame.market_share_loss.astype(int).to_numpy()
        scores = frame.exploratory_model_score.astype(float).to_numpy()
        if set(y) != {0, 1} or not np.isfinite(scores).all():
            raise ValueError(f"Invalid PR support for {model_id}")
        precision, recall, thresholds = precision_recall_curve(y, scores)
        for index, (p, r) in enumerate(zip(precision, recall)):
            rows.append({"model_id": model_id, "point_index": index,
                         "precision": float(p), "recall": float(r),
                         "score_threshold": float(thresholds[index]) if index < len(thresholds) else None})
    return pd.DataFrame(rows)


def derive_score_distribution(predictions):
    data = predictions[["model_id", "exploratory_model_score", "market_share_loss"]].copy()
    scores = pd.to_numeric(data.exploratory_model_score)
    if scores.isna().any() or not scores.between(0, 1).all():
        raise ValueError("Scores must be in [0,1]")
    data["score_bin_index"] = np.minimum(9, np.floor(scores * 10).astype(int))
    counts = data.groupby(["model_id", "score_bin_index", "market_share_loss"]).size().to_dict()
    rows = []
    for model_id in sorted(data.model_id.unique()):
        for index in range(10):
            for label in (0, 1):
                rows.append({"model_id": model_id, "score_bin_index": index,
                             "market_share_loss": label, "row_count": int(counts.get((model_id, index, label), 0)),
                             "score_bin_start": index / 10, "score_bin_end": (index + 1) / 10})
    result = pd.DataFrame(rows)
    if result.row_count.sum() != len(data):
        raise ValueError("Score bins do not reconcile to predictions")
    return result


UNIVERSE_COLUMNS = tuple("""commodity_code commodity_name partner_m49_code partner_name origin_year
trade_value_usd trade_quantity_tonnes unit_value_usd_per_tonne value_share partner_rank cr1 cr5 hhi
partner_count value_change_1y value_change_2y quantity_change_1y quantity_change_2y
unit_value_change_1y unit_value_change_2y share_change_1y share_change_2y share_cv_3y
unit_value_cv_3y consecutive_years_present exposure_value_usd exposure_share
exposure_value_percentile_within_commodity hhi_percentile_within_commodity dependency_component
deterioration_component volatility_component structural_watch_score priority_rank_within_commodity
priority_rank_global_normalized reason_1 reason_2 reason_3 reason_1_source reason_2_source
reason_3_source protocol_sha256 gold_batch_id input_sha256 analysis_status not_a_forecast
not_approved_for_alerting latest_observed_origin_year selection_scope selection_policy code_sha256""".split())
STRESS_COLUMNS = tuple("""commodity_code partner_m49_code origin_year priority_rank_within_commodity
exposure_value_usd trade_value_usd gold_batch_id input_sha256 protocol_sha256 reduction_fraction
scenario_exposure_usd scenario_kind not_a_forecast not_expected_loss scenario_disclaimer code_sha256""".split())
PREDICTION_COLUMNS = tuple("""commodity_code partner_m49_code partner_name origin_year target_year
trade_value_usd value_share market_share_loss model_id exploratory_model_score score_kind
not_approved_for_alerting analysis_status gold_batch_id input_sha256 source_audit_sha256
protocol_sha256 code_sha256""".split())
POPULATION_COLUMNS = tuple("""commodity_code partner_m49_code origin_year trade_partner_key
input_retained target_year target_in_range exclusion_reason label_status market_share_loss terminal_stage
gold_batch_id input_sha256 source_audit_sha256 protocol_sha256 code_sha256""".split())
CSV_COLUMNS = {
    "market_monitoring_universe.csv": UNIVERSE_COLUMNS,
    "market_watchlist.csv": UNIVERSE_COLUMNS,
    "stress_test.csv": STRESS_COLUMNS,
    "exploratory_predictions.csv": PREDICTION_COLUMNS,
    "population_audit.csv": POPULATION_COLUMNS,
}


def _validate_accounting(bundle):
    audit = bundle.artifacts["population_audit.csv"]
    accounts = bundle.metrics["population_accounting"]
    terminal = set(accounts["terminal_stage_names"])
    if not audit.terminal_stage.isin(terminal).all():
        raise ValueError("Unknown population terminal stage")
    for scope, frame in [("overall", audit)] + [
        (commodity, audit[audit.commodity_code.eq(commodity)])
        for commodity in bundle.metrics["source_scope"]["source_map"]]:
        expected = accounts["overall"] if scope == "overall" else accounts["by_commodity"][scope]
        actual = {"raw_source_rows": len(frame),
                  "input_rows_retained": int(frame.input_retained.sum())}
        for name in terminal:
            actual[name] = int(frame.terminal_stage.eq(name).sum())
        actual["eligible_origin_rows"] = sum(actual[x] for x in (
            "excluded_target_out_of_range", "unobserved_target_coverage", "purge_gap_rows",
            "train_rows", "validation_rows", "test_rows", "observed_other_rows"))
        actual["observed_labeled_rows"] = sum(actual[x] for x in (
            "purge_gap_rows", "train_rows", "validation_rows", "test_rows", "observed_other_rows"))
        for split in ("train", "validation", "test"):
            part = frame[frame.terminal_stage.eq(f"{split}_rows")]
            actual[f"{split}_positive_rows"] = int(part.market_share_loss.eq(1).sum())
            actual[f"{split}_negative_rows"] = int(part.market_share_loss.eq(0).sum())
        if any(expected.get(key) != value for key, value in actual.items()):
            raise ValueError(f"Population accounting mismatch: {scope}")
        if sum(actual[name] for name in terminal) != len(frame):
            raise ValueError(f"Population terminal stages overlap: {scope}")


def _metric_leaves(prefix, value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _metric_leaves(f"{prefix}.{key}", child)
    else:
        yield prefix, value


def _metric_rows(cards):
    for model in sorted(cards):
        for split in ("validation", "test"):
            card = cards[model][split]
            for name, value in card.items():
                for metric, item in _metric_leaves(name, value):
                    numeric = float(item) if isinstance(item, (int, float)) and not isinstance(item, bool) else None
                    yield {"model_id": model, "split_name": split, "metric_name": metric,
                           "metric_value": numeric,
                           "metric_text_value": str(item) if item is not None and numeric is None else None}


def _trade_partner_snapshot(snapshots):
    matches = [value for name, value in snapshots.items()
               if name == "fact_trade_partner" or name.endswith(".fact_trade_partner")]
    if len(matches) != 1 or not isinstance(matches[0], int):
        raise ValueError("Expected exactly one pinned fact_trade_partner snapshot")
    return matches[0]


def build_tables(bundle):
    """Create flat, checked table frames without touching Iceberg."""
    _validate_accounting(bundle)
    metrics = bundle.metrics
    lineage = {key: metrics[key] for key in LINEAGE}
    base = {"run_id": bundle.run_id, **lineage}
    run = pd.DataFrame([{**base, "created_at_utc": metrics["created_at_utc"],
                         "latest_data_year": metrics["latest_data_year"],
                         "gold_pointer_generation": metrics["gold_pointer_generation"],
                         "fact_trade_partner_snapshot_id": _trade_partner_snapshot(
                             metrics["gold_output_snapshots"]),
                         "candidate_selection_status": metrics["candidate_selection_status"],
                         "selected_model": metrics["selected_model"],
                         "operational_approval_status": metrics["operational_approval_status"],
                         "data_sufficiency_status": metrics["data_sufficiency_status"],
                         "validation_positive_support": metrics["validation_positive_support"],
                         "minimum_validation_positives": metrics["minimum_validation_positives"],
                         "monitoring_universe_rows": metrics["monitoring_universe_rows"],
                         "watchlist_rows": metrics["watchlist_rows"],
                         "stress_test_rows": metrics["stress_test_rows"],
                         "exploratory_prediction_rows": metrics["exploratory_prediction_rows"],
                         "artifact_hashes_sha256": bundle.artifact_digest,
                         "disclosures": " | ".join(bundle.governance["disclosures"])}])
    population = []
    for scope, counts in [("OVERALL", metrics["population_accounting"]["overall"])] + [
            (code, values) for code, values in
            sorted(metrics["population_accounting"]["by_commodity"].items())]:
        for name, value in counts.items():
            if isinstance(value, int) and not isinstance(value, bool):
                population.append({**base, "scope_type": "OVERALL" if scope == "OVERALL" else "COMMODITY",
                                   "commodity_code": None if scope == "OVERALL" else scope,
                                   "metric_name": name, "metric_value": value})
    scorecards = [{**base, **row} for row in _metric_rows(metrics["candidate_scorecards"])]
    tables = {"market_risk_runs": run,
              "market_risk_population_summary": pd.DataFrame(population),
              "market_risk_model_scorecards": pd.DataFrame(scorecards)}
    for table, filename in ARTIFACT_CSV.items():
        tables[table] = bundle.artifacts[filename].copy()
        tables[table].insert(0, "run_id", bundle.run_id)
    concentration = derive_concentration(bundle.input_frame)
    tables["market_risk_concentration_trend"] = concentration
    tables["market_risk_precision_recall_curve"] = derive_pr_curve(
        bundle.artifacts["exploratory_predictions.csv"])
    tables["market_risk_score_distribution"] = derive_score_distribution(
        bundle.artifacts["exploratory_predictions.csv"])
    for table in ("market_risk_concentration_trend", "market_risk_precision_recall_curve",
                  "market_risk_score_distribution"):
        for key, value in base.items():
            tables[table][key] = value
    for table, frame in tables.items():
        _require_grain(frame, GRAINS[table], table)
        _require_lineage(frame, metrics, table)
        if frame.empty:
            raise ValueError(f"Empty research table: {table}")
    if len(tables["market_risk_model_scorecards"].model_id.unique()) != 5:
        raise ValueError("Scorecards must cover five candidates")
    if tables["market_risk_score_distribution"].row_count.sum() != len(
            tables["market_risk_exploratory_predictions"]):
        raise ValueError("Score distribution does not reconcile")
    return tables


def _type(name, table):
    if name == "created_at_utc":
        return "TIMESTAMP WITH TIME ZONE"
    if name == "metric_value" and table == "market_risk_population_summary":
        return "BIGINT"
    if name in BOOLEAN:
        return "BOOLEAN"
    if name in NUMERIC_BIGINT:
        return "BIGINT"
    if name in NUMERIC_DOUBLE:
        return "DOUBLE"
    return "VARCHAR"


def _value(value, typ):
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return "NULL"
    if typ == "BOOLEAN":
        if isinstance(value, str):
            if value.lower() not in ("true", "false"):
                raise ValueError("Invalid boolean literal")
            return value.upper()
        return "TRUE" if bool(value) else "FALSE"
    if typ == "BIGINT":
        number = float(value)
        if not math.isfinite(number) or not number.is_integer():
            raise ValueError("Invalid BIGINT value")
        return str(int(number))
    if typ == "DOUBLE":
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Nonfinite DOUBLE value")
        return repr(number)
    string = str(value).replace("'", "''")
    if typ == "TIMESTAMP WITH TIME ZONE":
        datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return f"from_iso8601_timestamp('{string}')"
    return f"'{string}'"


class TrinoClient:
    def __init__(self, url=None):
        self.url = url or os.environ.get("ML_TRINO_URL", "http://127.0.0.1:8082/v1/statement")

    def execute(self, sql):
        headers = {"X-Trino-User": "ml-research-publisher", "X-Trino-Catalog": "iceberg"}
        next_request = request.Request(self.url, data=sql.encode(), headers=headers)
        rows, columns = [], None
        for _ in range(10000):
            with request.urlopen(next_request, timeout=120) as response:
                page = json.load(response)
            if page.get("error"):
                raise RuntimeError(page["error"]["message"])
            if page.get("columns"):
                columns = [item["name"] for item in page["columns"]]
            rows.extend(page.get("data", []))
            if not page.get("nextUri"):
                return [dict(zip(columns, row)) for row in rows] if columns else []
            next_request = request.Request(page["nextUri"], headers=headers)
        raise RuntimeError("Trino pagination did not finish")


def _tables_present(client):
    schemas = client.execute("SHOW SCHEMAS FROM iceberg")
    if not any("ml_research" in row.values() for row in schemas):
        return set()
    rows = client.execute(f"SHOW TABLES FROM {SCHEMA}")
    return {str(next(iter(row.values()))) for row in rows}


def _rows_for_run(client, table, run_id):
    safe = run_id.replace("'", "''")
    return client.execute(f"SELECT * FROM {SCHEMA}.{table} WHERE run_id = '{safe}'")


def _normalize(value, typ):
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    if typ == "BIGINT":
        return int(value)
    if typ == "DOUBLE":
        return float(value)
    if typ == "BOOLEAN":
        return value.lower() == "true" if isinstance(value, str) else bool(value)
    return str(value)


def _fingerprint_rows(rows, columns, table):
    normalized = []
    for row in rows:
        normalized.append({name: _normalize(row.get(name), _type(name, table)) for name in columns})
    normalized.sort(key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False))
    return hashlib.sha256(json.dumps(normalized, sort_keys=True,
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def verify_published(client, bundle, tables):
    present = _tables_present(client)
    if set(NAMES) - present:
        raise RuntimeError(f"Missing research tables: {sorted(set(NAMES) - present)}")
    run_rows = _rows_for_run(client, "market_risk_runs", bundle.run_id)
    if len(run_rows) != 1:
        raise RuntimeError("Research run registry is missing or duplicated")
    run = run_rows[0]
    expected_run = tables["market_risk_runs"].iloc[0]
    compare = list(LINEAGE) + ["artifact_hashes_sha256", "candidate_selection_status",
                               "selected_model", "operational_approval_status",
                               "validation_positive_support", "latest_data_year"]
    if any(_normalize(run.get(key), _type(key, "market_risk_runs")) !=
           _normalize(expected_run[key], _type(key, "market_risk_runs")) for key in compare):
        raise RuntimeError("Existing research run has different lineage or governance")
    for table, frame in tables.items():
        if table == "market_risk_runs":
            continue
        actual = _rows_for_run(client, table, bundle.run_id)
        if len(actual) != len(frame):
            raise RuntimeError(f"Partial or divergent table {table}: {len(actual)}/{len(frame)} rows")
        columns = list(frame.columns)
        if any(set(columns) - set(row) for row in actual):
            raise RuntimeError(f"Missing columns in {table}")
        _require_grain(pd.DataFrame(actual), GRAINS[table], table)
        expected_hash = _fingerprint_rows(frame.to_dict("records"), columns, table)
        actual_hash = _fingerprint_rows(actual, columns, table)
        if actual_hash != expected_hash:
            raise RuntimeError(f"Research table content differs: {table}")
    return "VERIFIED"


def publish(bundle, tables, client):
    """Append one run; a partial previous attempt is quarantined and rejected."""
    present = _tables_present(client)
    if "market_risk_runs" in present:
        existing = _rows_for_run(client, "market_risk_runs", bundle.run_id)
        if existing:
            verify_published(client, bundle, tables)
            return "UNCHANGED"
    for table in present.intersection(NAMES):
        if _rows_for_run(client, table, bundle.run_id):
            raise RuntimeError(f"Partial prior publish detected in {table}; no automatic repair")
    if "market_risk_runs" not in present and any(table in present for table in NAMES):
        # Tables can exist from other runs. Their rows for this run were checked above.
        pass
    if not present:
        client.execute("CREATE SCHEMA IF NOT EXISTS iceberg.ml_research "
                       "WITH (location = 's3://warehouse/ml_research/')")
    for table, frame in tables.items():
        if table not in present:
            columns = ", ".join(f"{name} {_type(name, table)}" for name in frame.columns)
            client.execute(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{table} ({columns}) "
                           "WITH (format = 'PARQUET')")
    for table in [name for name in NAMES if name != "market_risk_runs"] + ["market_risk_runs"]:
        frame = tables[table]
        cols = list(frame.columns)
        for start in range(0, len(frame), 100):
            chunk = frame.iloc[start:start + 100]
            values = []
            for row in chunk.itertuples(index=False, name=None):
                values.append("(" + ", ".join(_value(value, _type(col, table))
                                                for col, value in zip(cols, row)) + ")")
            client.execute(f"INSERT INTO {SCHEMA}.{table} ({', '.join(cols)}) VALUES " + ", ".join(values))
    verify_published(client, bundle, tables)
    return "PUBLISHED"


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--verify", action="store_true")
    modes.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    bundle = load_bundle(args.run_dir)
    tables = build_tables(bundle)
    print(json.dumps({"run_id": bundle.run_id, "gold_batch_id": bundle.metrics["gold_batch_id"],
                      "checks": "PASS", "expected_table_rows": {name: len(frame)
                          for name, frame in tables.items()}}, sort_keys=True))
    if not args.verify and not args.apply:
        return "DRY_RUN"
    connection = client or TrinoClient()
    result = verify_published(connection, bundle, tables) if args.verify else publish(
        bundle, tables, connection)
    print(result)
    return result


if __name__ == "__main__":
    main()
