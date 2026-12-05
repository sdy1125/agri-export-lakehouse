"""Leakage-safe direct XGBoost regression at each forecast horizon."""

from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import xgboost
from xgboost import XGBRegressor

from ml.shared.experiment import (
    add_months, load_experiment, regression_metrics, regression_scorecard,
    save_results,
)


MODEL_ID = "xgboost_regression"
CONFIGS = (
    {"name": "shallow", "n_estimators": 80, "max_depth": 2,
     "learning_rate": 0.05, "reg_lambda": 5.0},
    {"name": "moderate", "n_estimators": 120, "max_depth": 3,
     "learning_rate": 0.04, "reg_lambda": 10.0},
)


def predict_at(exp, origin: int, horizon: int, config: dict) -> float:
    x_train, y_train = exp.training_xy(origin, horizon)
    model = XGBRegressor(
        objective="reg:squarederror", random_state=42, n_jobs=1,
        subsample=1.0, colsample_bytree=1.0, tree_method="hist",
        n_estimators=config["n_estimators"], max_depth=config["max_depth"],
        learning_rate=config["learning_rate"], reg_lambda=config["reg_lambda"],
    )
    model.fit(x_train, y_train)
    value = float(model.predict(exp.x[origin].reshape(1, -1))[0])
    if not np.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid price forecast at {exp.periods[origin]}")
    return value


def evaluate(exp, split: str, horizon: int, config: dict):
    rows = []
    for origin, target in exp.evaluation_rows(split, horizon):
        baseline = exp.regression_baselines(origin, target)
        rows.append({
            "gold_batch_id": exp.batch_id, "split": split,
            "origin": exp.periods[origin], "target_period": exp.periods[target],
            "horizon": horizon, "model_id": MODEL_ID,
            "actual": float(exp.y[target]),
            "prediction": predict_at(exp, origin, horizon, config),
            "baseline_last_value": baseline["last_value"],
            "baseline_seasonal_naive": baseline["seasonal_naive"],
        })
    return pd.DataFrame(rows)


def run(batch_id: str | None = None):
    started = time.monotonic()
    exp = load_experiment(batch_id)
    predictions = []
    future_rows = []
    metrics = {
        "model_id": MODEL_ID, "gold_batch_id": exp.batch_id,
        "input_sha256": exp.csv_sha256,
        "split_protocol_sha256": exp.protocol_sha256,
        "backtest_label": exp.protocol["backtest_label"],
        "selection_metric": "validation_MAE",
        "horizons": {}, "libraries": {"pandas": pd.__version__,
                                     "numpy": np.__version__,
                                     "xgboost": xgboost.__version__},
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    for horizon in exp.protocol["horizons_months"]:
        candidates = []
        for config in CONFIGS:
            frame = evaluate(exp, "validation", horizon, config)
            score = regression_metrics(frame["actual"], frame["prediction"])["MAE"]
            candidates.append((score, config, frame))
        _, chosen, validation = min(candidates, key=lambda item: item[0])
        test = evaluate(exp, "test", horizon, chosen)
        predictions.extend((validation, test))
        future_rows.append({
            "gold_batch_id": exp.batch_id, "origin": exp.periods[-1],
            "target_period": add_months(exp.periods[-1], horizon),
            "horizon": horizon, "model_id": MODEL_ID,
            "prediction": predict_at(exp, len(exp.y) - 1, horizon, chosen),
            "unit": "USD/kg",
        })
        metrics["horizons"][str(horizon)] = {
            "chosen_config": chosen,
            "validation_candidates": {
                config["name"]: round(float(score), 8)
                for score, config, _ in candidates
            },
            **regression_scorecard(validation, test),
        }
    result = pd.concat(predictions, ignore_index=True).sort_values(
        ["horizon", "split", "target_period"])
    metrics["elapsed_seconds"] = round(time.monotonic() - started, 3)
    save_results("xgboost", result, pd.DataFrame(future_rows), metrics)
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id")
    args = parser.parse_args()
    result = run(args.batch_id)
    for horizon, values in result["horizons"].items():
        print(f"h={horizon} test MAE={values['test']['MAE']:.4f} "
              f"last-value={values['baseline_last_value_test']['MAE']:.4f}")
