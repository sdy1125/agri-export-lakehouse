import unittest

import pandas as pd

from ml.models.market_risk.input import validate_input, verify_pointer
from ml.models.market_risk.baseline import baseline_score
from ml.models.market_risk.panel import build_panel, load_protocol


class MarketRiskTests(unittest.TestCase):
    def setUp(self):
        self.protocol = load_protocol()

    def fixture(self):
        rows = []
        for year in range(2012, 2023):
            partners = ["276", "392", "840"]
            if year <= 2015:
                partners.append("124")
            if year == 2020:
                partners = ["276"]
            for partner in partners:
                value = {"276": 100.0, "392": 70.0, "840": 40.0, "124": 15.0}[partner]
                rows.append(dict(commodity_code="COFFEE", partner_m49_code=partner,
                                 partner_name=partner, calendar_year=year,
                                 trade_value_usd=value, trade_quantity_tonnes=value / 2,
                                 record_source_code="faostat_detailed_trade_matrix_coffee",
                                 observation_set_id="set", trade_partner_key=f"{year}-{partner}",
                                 trade_flow_code="EXPORT", statistical_scope_code="PARTNER_MATRIX",
                                 reporter_m49_code="704", partner_country_type="COUNTRY",
                                 valuation_basis_code="AS_PUBLISHED"))
        return pd.DataFrame(rows)

    def test_protocol_and_source_validation(self):
        self.assertEqual(self.protocol["horizon_years"], 2)
        self.assertEqual(self.protocol["selection_metric"], "PR_AUC")
        frame = self.fixture()
        validate_input(frame, self.protocol)
        bad = frame.copy()
        bad.loc[0, "record_source_code"] = "un_comtrade_annual"
        with self.assertRaisesRegex(ValueError, "Source/commodity"):
            validate_input(bad, self.protocol)
        bad = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_input(bad, self.protocol)

    def test_pointer_movement_fails(self):
        with self.assertRaisesRegex(RuntimeError, "moved"):
            verify_pointer([{"active_gold_batch_id": "a", "generation": 1}],
                           [{"active_gold_batch_id": "b", "generation": 2}])

    def test_coverage_and_future_feature_isolation(self):
        frame = self.fixture()
        panel = build_panel(frame, self.protocol)
        self.assertTrue(panel[(panel.origin_year == 2018) &
                              panel.exclusion_reason.eq("")].label_status.eq("UNOBSERVED").all())
        lost = panel[(panel.origin_year == 2015) & (panel.partner_m49_code == "124")].iloc[0]
        self.assertEqual(lost.label_status, "OBSERVED")
        self.assertEqual(lost.market_share_loss, 1)
        self.assertAlmostEqual(panel[(panel.commodity_code == "COFFEE") &
                                     (panel.origin_year == 2015)].value_share.sum(), 1)
        future = frame.copy()
        future.loc[future.calendar_year >= 2020, "trade_value_usd"] *= 100
        changed = build_panel(future, self.protocol)
        names = self.protocol["feature_names"]
        a = panel[panel.origin_year == 2019].sort_values("partner_m49_code")[names].reset_index(drop=True)
        b = changed[changed.origin_year == 2019].sort_values("partner_m49_code")[names].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b)

    def test_rule_threshold_cannot_flag_everyone_at_zero(self):
        frame = pd.DataFrame({"partner_rank": [1, 8], "share_change_1y": [-0.2, 0.2],
                              "share_cv_3y": [0.8, 0.1]})
        score = baseline_score(frame, 0.5)
        threshold = self.protocol["baseline_rule"]["threshold"]
        self.assertGreater(threshold, 0)
        self.assertEqual(list(score >= threshold), [True, False])


if __name__ == "__main__":
    unittest.main()
