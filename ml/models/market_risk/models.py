"""Leakage-aware exploratory candidates; selection is gated by event support."""

from dataclasses import dataclass
import hashlib
import json
import math

import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss,
                             confusion_matrix, f1_score, precision_score, recall_score)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier


@dataclass
class ModelRun:
    predictions: pd.DataFrame
    metrics: dict


def baseline_score(frame, high_cv):
    """Fixed equal thirds; the train-feature median is not a label-fitted threshold."""
    return ((frame.partner_rank.le(5).astype(float)
             + frame.share_change_1y.lt(0).astype(float)
             + frame.share_cv_3y.gt(high_cv).astype(float)) / 3).to_numpy()


def _rank_metrics(y, score, identifiers=None):
    names = ("precision_at_top_10_count", "recall_at_top_10_count",
             "lift_at_top_10_count", "top_10_count_denominator",
             "precision_at_top_10_percent", "recall_at_top_10_percent",
             "lift_at_top_10_percent", "top_10_percent_denominator")
    if not len(y) or len(np.unique(y)) != 2:
        return {"ranking_status": "INSUFFICIENT_SUPPORT",
                **{name: "INSUFFICIENT_SUPPORT" for name in names}}
    if identifiers is None:
        identifiers = pd.DataFrame(index=range(len(y)))
    else:
        identifiers = pd.DataFrame(identifiers).reset_index(drop=True)
    if len(identifiers) != len(y):
        raise ValueError("Ranking identifier length differs from scores")
    keys = identifiers.reindex(columns=["commodity_code", "partner_m49_code",
                                       "origin_year", "candidate_id"], fill_value="")
    keys = keys.assign(score=-score, row=range(len(y)))
    order = keys.sort_values(["score", "commodity_code", "partner_m49_code",
                              "origin_year", "candidate_id", "row"],
                             kind="stable").row.to_numpy()
    prevalence = float(y.mean())
    result = {"ranking_status": "EXPLORATORY_DIAGNOSTIC"}
    for suffix, k in (("count", min(10, len(y))),
                      ("percent", math.ceil(len(y) * 0.1))):
        positives = int(y[order[:k]].sum())
        precision = positives / k
        result[f"top_10_{suffix}_denominator"] = k
        result[f"precision_at_top_10_{suffix}"] = precision
        result[f"recall_at_top_10_{suffix}"] = positives / int(y.sum())
        result[f"lift_at_top_10_{suffix}"] = precision / prevalence
    return result


def scorecard(y, score, threshold=None, probability=False, identifiers=None):
    """PR-AUC uses continuous ranks; threshold metrics are distinct."""
    y = np.asarray(y, dtype=int)
    score = np.asarray(score, dtype=float)
    if len(y) != len(score) or not np.isfinite(score).all():
        raise ValueError("Invalid scorecard arrays")
    if probability and (np.any(score < 0) or np.any(score > 1)):
        raise ValueError("Brier requires continuous probability in [0,1]")
    supported = len(y) > 0 and len(np.unique(y)) == 2
    card = {"rows": len(y), "positives": int(y.sum()),
            "prevalence": float(y.mean()) if len(y) else "INSUFFICIENT_SUPPORT",
            "pr_auc": float(average_precision_score(y, score)) if supported else "INSUFFICIENT_SUPPORT",
            "brier": float(brier_score_loss(y, score)) if probability and len(y) else None,
            "score_kind": "uncalibrated_model_probability" if probability else "heuristic_rule_score",
            "threshold": threshold,
            **_rank_metrics(y, score, identifiers)}
    if threshold is None or not len(y):
        card.update(precision=None, recall=None, f1=None, confusion_matrix=None)
    else:
        pred = score >= threshold
        tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
        card.update(precision=float(precision_score(y, pred, zero_division=0)),
                    recall=float(recall_score(y, pred, zero_division=0)),
                    f1=float(f1_score(y, pred, zero_division=0)),
                    confusion_matrix={"tn": int(tn), "fp": int(fp),
                                      "fn": int(fn), "tp": int(tp)})
    return card


def bootstrap_ranking(y, score, protocol, identifiers=None):
    """Class-stratified descriptive uncertainty; never used for selection."""
    config = protocol["bootstrap"]
    y = np.asarray(y, dtype=int)
    score = np.asarray(score, dtype=float)
    minimum = config["minimum_positive_support"]
    if y.sum() < minimum or (len(y) - y.sum()) < minimum:
        return {"status": "INSUFFICIENT_SUPPORT", "positive_support": int(y.sum()),
                "valid_resamples": 0, "requested_resamples": config["resamples"]}
    rng = np.random.default_rng(config["seed"])
    pos = np.flatnonzero(y == 1)
    neg = np.flatnonzero(y == 0)
    metrics = {name: [] for name in ("pr_auc", "lift_at_top_10_count",
                                   "precision_at_top_10_count", "recall_at_top_10_count",
                                   "lift_at_top_10_percent", "precision_at_top_10_percent",
                                   "recall_at_top_10_percent")}
    for _ in range(config["resamples"]):
        sampled = np.concatenate((rng.choice(pos, len(pos), replace=True),
                                  rng.choice(neg, len(neg), replace=True)))
        sampled = rng.permutation(sampled)
        sampled_keys = None if identifiers is None else pd.DataFrame(identifiers).iloc[sampled]
        card = scorecard(y[sampled], score[sampled], identifiers=sampled_keys)
        if card["pr_auc"] == "INSUFFICIENT_SUPPORT":
            continue
        for name in metrics:
            metrics[name].append(card[name])
    valid = len(metrics["pr_auc"])
    if not valid:
        return {"status": "INSUFFICIENT_SUPPORT", "positive_support": int(y.sum()),
                "valid_resamples": 0, "requested_resamples": config["resamples"]}
    return {"status": "DESCRIPTIVE_BOOTSTRAP_NOT_SELECTION",
            "seed": config["seed"], "requested_resamples": config["resamples"],
            "valid_resamples": valid,
            "intervals": {name: {"median": float(np.median(values)),
                                 "lower_95": float(np.quantile(values, 0.025)),
                                 "upper_95": float(np.quantile(values, 0.975))}
                          for name, values in metrics.items()}}


def _estimator(name, train_y, protocol):
    imputer = SimpleImputer(strategy="median", keep_empty_features=True)
    if name.startswith("logistic_C_"):
        return Pipeline([("imputer", imputer), ("scaler", StandardScaler()),
                         ("classifier", LogisticRegression(
                             C=float(name.removeprefix("logistic_C_")),
                             class_weight="balanced", max_iter=1000,
                             random_state=42))])
    fixed = protocol["xgboost_fixed"]
    positive = int(np.asarray(train_y).sum())
    weight = float((len(train_y) - positive) / positive)
    return Pipeline([("imputer", imputer),
                     ("classifier", XGBClassifier(
                         **fixed, max_depth=int(name.removeprefix("xgboost_depth_")),
                         scale_pos_weight=weight, eval_metric="logloss"))])


def _fingerprint(estimator):
    details = {"imputer": estimator.named_steps["imputer"].statistics_.tolist()}
    if "scaler" in estimator.named_steps:
        details["scaler_mean"] = estimator.named_steps["scaler"].mean_.tolist()
        details["scaler_scale"] = estimator.named_steps["scaler"].scale_.tolist()
        details["classifier_coef"] = estimator.named_steps["classifier"].coef_.tolist()
    else:
        details["booster_dump"] = estimator.named_steps["classifier"].get_booster().get_dump()
        details["scale_pos_weight"] = estimator.named_steps["classifier"].get_params()["scale_pos_weight"]
    return hashlib.sha256(json.dumps(details, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _candidate_names(protocol):
    return ([f"logistic_C_{value}" for value in protocol["logistic_grid_C"]] +
            [f"xgboost_depth_{value}" for value in protocol["xgboost_grid_depth"]])


def _threshold_from_validation(y, score):
    """Select F1 threshold on validation only, after the event-support gate."""
    values = sorted(set(float(x) for x in np.linspace(0.05, 0.95, 19)) |
                    set(float(x) for x in score))
    return max(values, key=lambda t: (f1_score(y, score >= t, zero_division=0),
                                      recall_score(y, score >= t, zero_division=0), t))


def fit_and_evaluate(splits, protocol):
    train, validation, test = (splits[name] for name in ("train", "validation", "test"))
    features = protocol["feature_names"]
    x_train, y_train = train[features], train.market_share_loss.astype(int).to_numpy()
    x_val, y_val = validation[features], validation.market_share_loss.astype(int).to_numpy()
    x_test, y_test = test[features], test.market_share_loss.astype(int).to_numpy()
    if len(np.unique(y_train)) != 2:
        raise ValueError("Train requires both classes")
    high_cv = float(train.share_cv_3y.median())
    models = {}
    val_scores = {"business_rule_baseline": baseline_score(validation, high_cv)}
    fingerprints = {}
    for name in _candidate_names(protocol):
        estimator = _estimator(name, y_train, protocol)
        estimator.fit(x_train, y_train)
        fingerprints[name] = _fingerprint(estimator)
        models[name] = estimator
        val_scores[name] = estimator.predict_proba(x_val)[:, 1]
    val_positives = int(y_val.sum())
    gate = val_positives >= protocol["minimum_validation_positives"]
    thresholds = {"business_rule_baseline": protocol["baseline_rule"]["threshold"]}
    if gate:
        thresholds.update({name: _threshold_from_validation(y_val, val_scores[name])
                           for name in models})
    else:
        thresholds.update({name: None for name in models})
    cards = {}
    for name in val_scores:
        probability = name != "business_rule_baseline"
        cards[name] = {
            "validation": scorecard(y_val, val_scores[name], thresholds[name], probability,
                                    validation),
            "uncertainty_validation": bootstrap_ranking(y_val, val_scores[name], protocol,
                                                         validation),
        }
    selected = None
    selection_status = "DATA_INSUFFICIENT_FOR_MODEL_SELECTION"
    if gate:
        best_ap = max(cards[name]["validation"]["pr_auc"] for name in val_scores)
        baseline_recall = cards["business_rule_baseline"]["validation"]["recall"]
        tolerance = protocol["selection_tolerance_pr_auc"]
        logistic = [name for name in models if name.startswith("logistic_") and
                    cards[name]["validation"]["pr_auc"] >= best_ap - tolerance and
                    cards[name]["validation"]["recall"] >= baseline_recall]
        if logistic:
            selected = max(logistic, key=lambda n: (cards[n]["validation"]["pr_auc"], -float(n.split("_")[-1])))
        else:
            best_model = max(models, key=lambda n: cards[n]["validation"]["pr_auc"])
            if cards[best_model]["validation"]["pr_auc"] >= best_ap - tolerance:
                selected = best_model
        selection_status = "SELECTED_FOR_RESEARCH" if selected else "BASELINE_ONLY"
    # The final test is touched only after the validation-only decision is frozen.
    test_scores = {"business_rule_baseline": baseline_score(test, high_cv)}
    for name, estimator in models.items():
        test_scores[name] = estimator.predict_proba(x_test)[:, 1]
    for name, score in test_scores.items():
        probability = name != "business_rule_baseline"
        cards[name]["test"] = scorecard(y_test, score, thresholds[name], probability, test)
        cards[name]["uncertainty_test"] = bootstrap_ranking(y_test, score, protocol, test)
    predictions = []
    columns = ["commodity_code", "partner_m49_code", "partner_name", "origin_year",
               "target_year", "trade_value_usd", "value_share", "market_share_loss"]
    for name, score in test_scores.items():
        rows = test[columns].copy()
        rows["model_id"] = name
        rows["exploratory_model_score"] = score
        rows["score_kind"] = ("heuristic_rule_score_not_probability" if name ==
                              "business_rule_baseline" else "uncalibrated_model_probability")
        rows["not_approved_for_alerting"] = True
        rows["analysis_status"] = "reconstructed_historical_backtest"
        predictions.append(rows)
    prediction_frame = pd.concat(predictions, ignore_index=True)
    metrics = {
        "candidate_selection_status": selection_status,
        "selected_model": selected,
        "operational_approval_status": "DO_NOT_DEPLOY",
        "data_sufficiency_status": ("VALIDATION_POSITIVES_AT_LEAST_10" if gate else
                                    "VALIDATION_POSITIVES_BELOW_10"),
        "validation_positive_support": val_positives,
        "minimum_validation_positives": protocol["minimum_validation_positives"],
        "candidate_scorecards": cards,
        "training_fingerprints": fingerprints,
        "train_positive_weight": float((len(y_train) - y_train.sum()) / y_train.sum()),
        "baseline_high_cv_train_median": high_cv,
        "selection_metric": "validation_PR_AUC_only_if_support_gate_passes",
        "pr_auc_definition": "sklearn average_precision_score; stepwise precision-recall area, threshold-independent",
        "threshold_policy": {"baseline_fixed": thresholds["business_rule_baseline"],
                             "model_thresholds": {name: thresholds[name] for name in models},
                             "metric": "validation_F1_not_PR_AUC",
                             "applied_to_alerts": False},
        "calibration_status": ("insufficient_support_for_calibration" if not gate else
                               "descriptive_only_no_calibration_model"),
        "test_is_untouched_for_selection": True,
        "library_versions": {"numpy": np.__version__, "pandas": pd.__version__,
                             "scikit_learn": sklearn.__version__, "xgboost": xgboost.__version__},
    }
    return ModelRun(prediction_frame, metrics)


def rolling_diagnostics(panel, protocol):
    """All fixed folds; no fold is used for candidate/threshold selection."""
    observed = panel[(panel.exclusion_reason == "") &
                     (panel.label_status == "OBSERVED")]
    outputs = []
    for year in protocol["rolling_origin_years"]:
        train = observed[(observed.origin_year < year) & (observed.target_year <= year)]
        score = observed[observed.origin_year == year]
        result = {"score_origin_year": year, "train_rows": len(train),
                  "score_rows": len(score),
                  "train_positive_rows": int(train.market_share_loss.eq(1).sum()),
                  "score_positive_rows": int(score.market_share_loss.eq(1).sum()),
                  "max_train_target_year": int(train.target_year.max()) if len(train) else None,
                  "role": "rolling_origin_diagnostic_not_independent_final_test"}
        if (len(train) == 0 or len(score) == 0 or
                result["train_positive_rows"] < protocol["minimum_validation_positives"] or
                result["score_positive_rows"] < protocol["minimum_validation_positives"] or
                train.market_share_loss.nunique() != 2 or score.market_share_loss.nunique() != 2):
            result["status"] = "DATA_INSUFFICIENT"
        else:
            results = {}
            y_train = train.market_share_loss.astype(int).to_numpy()
            y_score = score.market_share_loss.astype(int).to_numpy()
            high_cv = float(train.share_cv_3y.median())
            results["business_rule_baseline"] = scorecard(
                y_score, baseline_score(score, high_cv), probability=False, identifiers=score)
            for name in _candidate_names(protocol):
                model = _estimator(name, y_train, protocol)
                model.fit(train[protocol["feature_names"]], y_train)
                results[name] = scorecard(y_score,
                                          model.predict_proba(score[protocol["feature_names"]])[:, 1],
                                          probability=True, identifiers=score)
            result["status"] = "DIAGNOSTIC_ONLY"
            result["candidate_scorecards"] = results
        outputs.append(result)
    return outputs
