"""Regression contracts for ranking and the historical structural monitor."""

import json
import unittest

import numpy as np
import pandas as pd

from ml.models.market_risk.models import scorecard
from ml.models.market_risk.input import load_input
from ml.models.market_risk.panel import build_panel, load_protocol
from ml.models.market_risk.watchlist import build_monitoring_universe, build_watchlist, build_stress
from tests.ml.test_market_risk_v2 import source_fixture


class RankingContractTests(unittest.TestCase):
    def test_count_and_percent_are_distinct_and_ties_are_keyed(self):
        keys = pd.DataFrame({"commodity_code": ["COFFEE"] * 110,
                             "partner_m49_code": [f"{i:03d}" for i in reversed(range(110))],
                             "origin_year": [2020] * 110})
        y = np.zeros(110, dtype=int)
        y[99] = 1  # partner 010: inside top 11, outside top 10
        y[109] = 1  # partner 000: inside both
        score = np.ones(110)
        card = scorecard(y, score, identifiers=keys)
        self.assertEqual(card["top_10_count_denominator"], 10)
        self.assertEqual(card["top_10_percent_denominator"], 11)
        self.assertAlmostEqual(card["precision_at_top_10_count"], 0.1)
        self.assertAlmostEqual(card["precision_at_top_10_percent"], 2 / 11)
        for forbidden in ("precision_at_10", "lift_top_10", "lift_at_top10"):
            self.assertNotIn(forbidden, card)
        shuffled = keys.sample(frac=1, random_state=7)
        same = scorecard(y[shuffled.index], score[shuffled.index],
                         identifiers=shuffled.reset_index(drop=True))
        self.assertEqual(card, same)

    def test_insufficient_support_is_explicit(self):
        for y, score in (([], []), ([0, 0], [0.1, 0.2]), ([1, 1], [0.1, 0.2])):
            card = scorecard(y, score)
            self.assertEqual(card["ranking_status"], "INSUFFICIENT_SUPPORT")
            self.assertEqual(card["precision_at_top_10_count"], "INSUFFICIENT_SUPPORT")


class MonitorContractTests(unittest.TestCase):
    def setUp(self):
        self.protocol = load_protocol()
        self.lineage = {"gold_batch_id": "gold-test", "input_sha256": "a",
                        "protocol_sha256": "b"}
        self.panel = build_panel(source_fixture()[0], self.protocol)

    def test_universe_watchlist_rank_reasons_and_stress(self):
        universe = build_monitoring_universe(self.panel, self.protocol, self.lineage)
        watch = build_watchlist(universe, self.protocol)
        self.assertEqual(universe.origin_year.nunique(), 1)
        self.assertEqual(universe.origin_year.iloc[0], self.panel.loc[
            self.panel.exclusion_reason.eq(""), "origin_year"].max())
        self.assertEqual(len(watch), min(5, len(universe)))
        self.assertEqual(watch.priority_rank_within_commodity.tolist(), list(range(1, len(watch)+1)))
        self.assertTrue(watch.not_approved_for_alerting.all())
        self.assertTrue(universe.not_a_forecast.all())
        self.assertEqual(watch.selection_scope.unique().tolist(), ["TOP_5_PER_COMMODITY"])
        self.assertEqual(universe.selection_scope.unique().tolist(),
                         ["ALL_ELIGIBLE_LATEST_OBSERVED_ROWS"])
        self.assertTrue(np.allclose(universe.structural_watch_score,
                                    universe[["dependency_component", "deterioration_component",
                                              "volatility_component"]].mean(axis=1)))
        for col in ("dependency_component", "deterioration_component",
                    "volatility_component", "structural_watch_score"):
            self.assertTrue(universe[col].between(0, 1).all())
        for i in range(1, 4):
            self.assertTrue(universe[f"reason_{i}"].notna().all())
            self.assertTrue(universe[f"reason_{i}_source"].notna().all())
        stress = build_stress(watch, self.protocol)
        self.assertEqual(len(stress), 3 * len(watch))
        self.assertTrue(stress.not_expected_loss.all())
        self.assertEqual(stress.scenario_kind.unique().tolist(), ["HYPOTHETICAL_EXPOSURE"])

    def test_reasons_have_threshold_and_fallback_evidence(self):
        universe = build_monitoring_universe(self.panel, self.protocol, self.lineage)
        for row in universe.to_dict("records"):
            for i in range(1, 4):
                source = json.loads(row[f"reason_{i}_source"])
                self.assertAlmostEqual(source["raw_value"], float(row[source["raw_feature"]])
                                       if source["raw_feature"] in row else
                                       float((min(row["share_change_1y"], 0) * -1 +
                                              min(row["share_change_2y"], 0) * -1) / 2))
                if source["condition"] == ">= 0.75":
                    self.assertGreaterEqual(source["normalized_score"], 0.75)
                else:
                    self.assertLess(source["normalized_score"], 0.75)

    def test_current_immutable_batch_counts_when_available(self):
        batch = "gold-28ec4fc853722de64cb3fbee"
        try:
            frame, _ = load_input(batch)
        except FileNotFoundError:
            self.skipTest("Immutable local batch not present")
        panel = build_panel(frame, self.protocol)
        lineage = {"gold_batch_id": batch, "input_sha256": "test", "protocol_sha256": "test"}
        universe = build_monitoring_universe(panel, self.protocol, lineage)
        watch = build_watchlist(universe, self.protocol)
        self.assertEqual(universe.origin_year.unique().tolist(), [2023])
        self.assertEqual(universe.commodity_code.value_counts().to_dict(),
                         {"COFFEE": 21, "PEPPER": 21, "RUBBER": 12})
        self.assertEqual(watch.commodity_code.value_counts().to_dict(),
                         {"COFFEE": 5, "PEPPER": 5, "RUBBER": 5})
        self.assertEqual(len(build_stress(watch, self.protocol)), 45)


if __name__ == "__main__":
    unittest.main()
