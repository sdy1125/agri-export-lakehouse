"""Leakage-safe, release-pinned monthly Robusta experiment contract."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score


ROOT = Path(__file__).resolve().parents[1]
LABELS = ("UP", "DOWN", "FLAT")
FEATURES = (
    "price", "lag_1", "lag_2", "lag_3", "lag_6", "lag_12",
    "change_1", "change_3", "change_12", "mean_3", "mean_6",
    "mean_12", "std_3", "month_sin", "month_cos",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def month_number(code: str) -> int:
    period = pd.Period(code, freq="M")
    if str(period) != code:
        raise ValueError(f"Invalid month code: {code}")
    return period.ordinal


def add_months(code: str, count: int) -> str:
    return str(pd.Period(code, freq="M") + count)


@dataclass
class Experiment:
    batch_id: str
    frame: pd.DataFrame
    manifest: dict
    protocol: dict
    csv_sha256: str
    protocol_sha256: str

    def __post_init__(self):
        self.periods = self.frame["period_code"].tolist()
        self.index = {period: i for i, period in enumerate(self.periods)}
        self.y = self.frame["y_usd_per_kg"].to_numpy(dtype=float)
        self.x = np.full((len(self.y), len(FEATURES)), np.nan, dtype=float)
        for i in range(12, len(self.y)):
            y = self.y
            month = int(self.periods[i][5:7])
            self.x[i] = (
                y[i], y[i - 1], y[i - 2], y[i - 3], y[i - 6],
                y[i - 12], y[i] - y[i - 1], y[i] - y[i - 3],
                y[i] - y[i - 12], np.mean(y[i - 2:i + 1]),
                np.mean(y[i - 5:i + 1]), np.mean(y[i - 11:i + 1]),
                np.std(y[i - 2:i + 1]),
                np.sin(2 * np.pi * month / 12),
                np.cos(2 * np.pi * month / 12),
            )

    def evaluation_rows(self, split: str, horizon: int):
        if split not in {"validation", "test"}:
            raise ValueError(f"Unknown split: {split}")
        if horizon not in self.protocol["horizons_months"]:
            raise ValueError(f"Unknown horizon: {horizon}")
        first = self.protocol[f"{split}_target_start"]
        last = self.protocol[f"{split}_target_end"]
        targets = [i for i, period in enumerate(self.periods)
                   if first <= period <= last]
        expected = month_number(last) - month_number(first) + 1
        if len(targets) != expected:
            raise ValueError(f"Incomplete {split} target range")
        for target in targets:
            origin = target - horizon
            if origin < 12:
                raise ValueError("Insufficient feature history")
            yield origin, target

    def training_indices(self, origin: int, horizon: int) -> np.ndarray:
        # A label for source month k is known only after target k+h.
        indices = np.arange(12, origin - horizon + 1, dtype=int)
        if len(indices) < self.protocol["minimum_training_targets"]:
            raise ValueError("Insufficient training targets at origin")
        if np.any(indices + horizon > origin):
            raise AssertionError("Training target is later than origin")
        return indices

    def training_xy(self, origin: int, horizon: int, classification=False):
        indices = self.training_indices(origin, horizon)
        target = indices + horizon
        response = (self.directions(indices, target) if classification
                    else self.y[target])
        return self.x[indices], response

    def directions(self, origins, targets):
        change = self.y[targets] - self.y[origins]
        return np.where(change > 0, "UP", np.where(change < 0, "DOWN", "FLAT"))

    def regression_baselines(self, origin: int, target: int):
        seasonal = target - 12
        if seasonal > origin:
            raise AssertionError("Seasonal baseline used an unseen price")
        return {"last_value": float(self.y[origin]),
                "seasonal_naive": float(self.y[seasonal])}

    def majority_baseline(self, origin: int, horizon: int):
        _, labels = self.training_xy(origin, horizon, classification=True)
        counts = {label: int(np.sum(labels == label)) for label in LABELS}
        return max(LABELS, key=lambda label: counts[label])


def load_experiment(batch_id: str | None = None) -> Experiment:
    base = ROOT / "data" / "robusta_world"
    if batch_id is None:
        candidates = [p for p in base.glob("gold-*/manifest.json")]
        if len(candidates) != 1:
            raise ValueError("Specify --batch-id when zero or multiple ML inputs exist")
        batch_id = candidates[0].parent.name
    directory = base / batch_id
    manifest_path = directory / "manifest.json"
    csv_path = directory / "price_monthly.csv"
    protocol_path = ROOT / "shared" / "split_protocol.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    digest = sha256(csv_path)
    if manifest["gold_batch_id"] != batch_id or manifest["csv_sha256"] != digest:
        raise ValueError("Gold batch or immutable input checksum mismatch")
    if manifest["series_code"] != protocol["series_code"] or manifest["unit"] != protocol["unit"]:
        raise ValueError("Series or unit does not match split protocol")
    frame = pd.read_csv(csv_path, dtype={"period_code": str})
    if len(frame) != manifest["row_count"] or frame.empty:
        raise ValueError("Input row count does not match manifest")
    periods = frame["period_code"].tolist()
    numbers = [month_number(period) for period in periods]
    if any(b != a + 1 for a, b in zip(numbers, numbers[1:])):
        raise ValueError("Price input has missing, duplicate or unordered months")
    if periods[0] != manifest["first_period"] or periods[-1] != manifest["last_period"]:
        raise ValueError("Price input date range does not match manifest")
    values = pd.to_numeric(frame["y_usd_per_kg"], errors="raise").to_numpy(dtype=float)
    if not np.all(np.isfinite(values)) or np.any(values <= 0):
        raise ValueError("Robusta price must be finite and positive")
    for name, wanted in (("series_code", protocol["series_code"]),
                         ("record_source_code", "world_bank_pink_sheet"),
                         ("market_scope", "GLOBAL"),
                         ("price_type", "WORLD"),
                         ("native_currency_code", "USD"),
                         ("frequency_code", "MONTH")):
        if not frame[name].eq(wanted).all():
            raise ValueError(f"Input scope mismatch: {name}")
    if not frame["native_unit_code"].str.lower().eq("usd/kg").all():
        raise ValueError("Input unit mismatch")
    if not frame["price_key"].is_unique or frame["observation_set_id"].isna().any():
        raise ValueError("Duplicate price key or missing observation set")
    frame["y_usd_per_kg"] = values
    result = Experiment(batch_id, frame, manifest, protocol, digest,
                        sha256(protocol_path))
    for horizon in protocol["horizons_months"]:
        for split in ("validation", "test"):
            list(result.evaluation_rows(split, horizon))
    return result


def regression_metrics(actual, prediction) -> dict:
    a = np.asarray(actual, dtype=float)
    p = np.asarray(prediction, dtype=float)
    if len(a) == 0 or not np.all(np.isfinite(p)):
        raise ValueError("Missing or nonfinite regression predictions")
    error = a - p
    return {"n": len(a), "MAE": float(np.mean(np.abs(error))),
            "RMSE": float(np.sqrt(np.mean(error ** 2))),
            "MAPE_pct": float(100 * np.mean(np.abs(error) / a)),
            "bias_actual_minus_forecast": float(np.mean(error))}


def regression_scorecard(validation: pd.DataFrame,
                         test: pd.DataFrame) -> dict:
    """Score a price model and both baselines on the same target rows."""
    return {
        "validation": regression_metrics(validation["actual"],
                                         validation["prediction"]),
        "test": regression_metrics(test["actual"], test["prediction"]),
        "baseline_last_value_validation": regression_metrics(
            validation["actual"], validation["baseline_last_value"]),
        "baseline_last_value_test": regression_metrics(
            test["actual"], test["baseline_last_value"]),
        "baseline_seasonal_naive_validation": regression_metrics(
            validation["actual"], validation["baseline_seasonal_naive"]),
        "baseline_seasonal_naive_test": regression_metrics(
            test["actual"], test["baseline_seasonal_naive"]),
    }


def classification_metrics(actual, prediction) -> dict:
    a = list(actual)
    p = list(prediction)
    if not a or len(a) != len(p):
        raise ValueError("Missing or mismatched classification predictions")
    return {"n": len(a), "accuracy": float(accuracy_score(a, p)),
            "weighted_F1": float(f1_score(a, p, labels=LABELS,
                                           average="weighted", zero_division=0)),
            "class_support": {label: a.count(label) for label in LABELS},
            "confusion_matrix": confusion_matrix(a, p, labels=LABELS).tolist(),
            "labels": list(LABELS)}


def output_dir(model_name: str) -> Path:
    path = ROOT / "models" / model_name / "outputs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_results(model_name: str, predictions: pd.DataFrame, future: pd.DataFrame,
                 metrics: dict):
    path = output_dir(model_name)
    keys = ["split", "origin", "target_period", "horizon", "model_id"]
    if predictions.duplicated(keys).any():
        raise ValueError("Duplicate prediction grain")
    predictions.to_csv(path / "predictions.csv", index=False)
    future.to_csv(path / "future_forecast.csv", index=False)
    metrics["predictions_sha256"] = sha256(path / "predictions.csv")
    metrics["future_forecast_sha256"] = sha256(path / "future_forecast.csv")
    (path / "metrics.json").write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
