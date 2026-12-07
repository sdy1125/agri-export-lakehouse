"""Duy's XGBoost candidate can be tested before full package integration."""

import unittest

import numpy as np

from ml.models.market_risk.xgboost_model import build_xgboost_candidate


class XGBoostCandidateTests(unittest.TestCase):
    def test_train_only_class_weight(self):
        data = np.array([[1.0], [2.0], [3.0], [4.0]])
        labels = np.array([0, 0, 0, 1])
        protocol = {"xgboost_fixed": {
            "n_estimators": 2, "learning_rate": 0.05,
            "subsample": 0.8, "colsample_bytree": 0.8,
            "reg_lambda": 5, "random_state": 42, "n_jobs": 1,
        }}
        model = build_xgboost_candidate(2, labels, protocol).fit(data, labels)
        self.assertEqual(
            model.named_steps["classifier"].get_params()["scale_pos_weight"],
            3.0)
        self.assertEqual(model.predict_proba(data).shape, (4, 2))


if __name__ == "__main__":
    unittest.main()
