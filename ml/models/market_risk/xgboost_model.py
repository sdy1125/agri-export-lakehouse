"""XGBoost candidate owned by the XGBoost workstream."""

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from xgboost import XGBClassifier


def build_xgboost_candidate(depth, train_y, protocol):
    """Compute class weight from train labels only, then build a fixed candidate."""
    labels = np.asarray(train_y)
    positive = int(labels.sum())
    if positive <= 0 or positive >= len(labels):
        raise ValueError("Training labels must contain both classes")
    weight = float((len(labels) - positive) / positive)
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("classifier", XGBClassifier(
            **protocol["xgboost_fixed"], max_depth=int(depth),
            scale_pos_weight=weight, eval_metric="logloss")),
    ])
