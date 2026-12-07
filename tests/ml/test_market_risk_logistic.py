"""My's Logistic candidate can be tested before full package integration."""

import unittest

import numpy as np

from ml.models.market_risk.logistic_model import build_logistic_candidate


class LogisticCandidateTests(unittest.TestCase):
    def test_imputer_and_scaler_fit_on_train(self):
        data = np.array([[1.0, 1.0], [2.0, np.nan],
                         [3.0, 3.0], [4.0, 4.0]])
        labels = np.array([0, 0, 1, 1])
        model = build_logistic_candidate(0.1).fit(data, labels)
        self.assertEqual(model.named_steps["imputer"].statistics_[1], 3.0)
        self.assertEqual(model.named_steps["classifier"].class_weight, "balanced")
        self.assertEqual(model.predict_proba(data).shape, (4, 2))


if __name__ == "__main__":
    unittest.main()
