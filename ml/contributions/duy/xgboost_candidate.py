"""XGBoost candidate extracted for independent team ownership.

The shared pipeline supplies train/validation/test splits and evaluation.
Class weight must be calculated from training labels only.
"""

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from xgboost import XGBClassifier


def build_xgboost_candidate(depth, train_y, protocol):
    """Match the canonical XGBoost branch in market_risk/models.py."""
    labels = np.asarray(train_y)
    positives = int(labels.sum())
    if positives <= 0 or positives >= len(labels):
        raise ValueError("Training labels must contain both classes")
    weight = float((len(labels) - positives) / positives)
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("classifier", XGBClassifier(
            **protocol["xgboost_fixed"], max_depth=int(depth),
            scale_pos_weight=weight, eval_metric="logloss")),
    ])
