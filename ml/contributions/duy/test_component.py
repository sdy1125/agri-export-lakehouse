"""Small isolated check for Duy's extracted XGBoost pipeline."""

import unittest

import numpy as np

from xgboost_candidate import build_xgboost_candidate


class XGBoostCandidateTest(unittest.TestCase):
    def test_class_weight_uses_training_labels(self):
        train = np.array([[1.], [2.], [3.], [4.]])
        labels = np.array([0, 0, 0, 1])
        protocol = {"xgboost_fixed": {
            "n_estimators": 2, "learning_rate": 0.05,
            "subsample": 0.8, "colsample_bytree": 0.8,
            "reg_lambda": 5, "random_state": 42, "n_jobs": 1,
        }}
        model = build_xgboost_candidate(2, labels, protocol).fit(train, labels)
        self.assertEqual(model.named_steps["classifier"].get_params()["scale_pos_weight"], 3.0)
        self.assertEqual(model.predict_proba(train).shape, (4, 2))


if __name__ == "__main__":
    unittest.main()
