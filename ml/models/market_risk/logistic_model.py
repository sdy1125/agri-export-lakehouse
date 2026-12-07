"""Logistic Regression candidate owned by the Logistic workstream."""

from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def build_logistic_candidate(c_value):
    """Fit this pipeline only on the training split."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scaler", StandardScaler()),
        ("classifier", LogisticRegression(
            C=float(c_value), class_weight="balanced", max_iter=1000,
            random_state=42)),
    ])
