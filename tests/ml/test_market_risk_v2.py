"""Contracts for population accounting, governance, and structural monitoring."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from ml.models.market_risk.input import export_input
from ml.models.market_risk.models import fit_and_evaluate, scorecard, rolling_diagnostics
from ml.models.market_risk.panel import (
    build_panel, build_population_audit, load_protocol, split_panel,
    summarize_population,
)
from ml.models.market_risk.watchlist import (build_monitoring_universe,
                                             build_stress, build_watchlist)
from ml.models.market_risk import train as train_module
from tests.ml import test_market_risk as legacy_tests


def source_fixture():
    frame = legacy_tests.MarketRiskTests().fixture()
    zero = frame.iloc[[0]].copy()
    zero["partner_m49_code"] = "999"
    zero["trade_partner_key"] = "zero-key"
    zero["trade_value_usd"] = 0.0
    return frame, pd.concat([frame, zero], ignore_index=True)


class PopulationAuditTests(unittest.TestCase):
    def setUp(self):
        self.protocol = load_protocol()

    def test_forecast_grain_and_exclusive_terminal_stages(self):
        retained, raw = source_fixture()
        panel = build_panel(retained, self.protocol)
        audit = build_population_audit(panel, raw, self.protocol)
        summary = summarize_population(audit, self.protocol)
        grain = ["commodity_code", "partner_m49_code", "origin_year"]
        self.assertEqual(len(audit), len(raw))
        self.assertFalse(audit.duplicated(grain).any())
        self.assertEqual(summary["overall"]["raw_source_rows"], len(raw))
        self.assertEqual(summary["overall"]["excluded_nonpositive_value_or_quantity"], 1)
        self.assertEqual(summary["overall"]["input_rows_retained"], len(retained))
        self.assertEqual(summary["overall"]["eligible_origin_rows"],
                         int((panel.exclusion_reason == "").sum()))
        eligible = audit[audit.exclusion_reason.eq("") & audit.input_retained]
        observed = eligible[eligible.target_in_range]
        self.assertEqual(len(observed),
                         summary["overall"]["observed_labeled_rows"] +
                         summary["overall"]["unobserved_target_coverage"])
        self.assertEqual(len(audit), audit.terminal_stage.notna().sum())
        self.assertEqual(sum(summary["by_commodity"]["COFFEE"][name] for name in
                             summary["terminal_stage_names"]), len(raw))
        self.assertLess(summary["overall"]["observed_labeled_rows"] +
                        summary["overall"]["unobserved_target_coverage"], len(retained))

    def test_missing_partner_label_and_coverage(self):
        retained, raw = source_fixture()
        panel = build_panel(retained, self.protocol)
        audit = build_population_audit(panel, raw, self.protocol)
        lost = audit[(audit.origin_year == 2015) &
                     (audit.partner_m49_code == "124")].iloc[0]
        self.assertEqual(lost.label_status, "OBSERVED")
        self.assertEqual(lost.market_share_loss, 1)
        undercovered = audit[(audit.origin_year == 2018) & audit.exclusion_reason.eq("")]
        self.assertTrue(undercovered.label_status.eq("UNOBSERVED").all())
        self.assertTrue(undercovered.market_share_loss.isna().all())

    def test_split_excludes_unobserved_and_enforces_boundary(self):
        protocol = copy.deepcopy(self.protocol)
        protocol["splits"]["train"].append(2018)
        retained, _ = source_fixture()
        panel = build_panel(retained, self.protocol)
        # A special assertion must reject an information-invalid split.
        with self.assertRaisesRegex(ValueError, "boundary|postdate"):
            split_panel(panel, protocol)

    def test_input_export_is_immutable_and_pointer_pinned(self):
        retained, raw = source_fixture()
        state = {"changed": False, "move_pointer": False, "pointer_reads": 0}
        pointer = {"active_gold_batch_id": "gold-test", "generation": 7}
        def fake_query(sql):
            if "publication_pointer" in sql:
                state["pointer_reads"] += 1
                return [{**pointer, "generation": 8 if state["move_pointer"] and
                         state["pointer_reads"] % 2 == 0 else 7}]
            if "release_registry" in sql:
                return [{"source_namespace": "gold_candidate_test", "status": "PUBLISHED",
                         "output_snapshots_json": json.dumps({"fact_trade_partner": 123})}]
            source = retained if "AND f.trade_value_usd > 0 AND f.trade_quantity_tonnes > 0" in sql else raw
            values = source.copy()
            if state["changed"]:
                values.loc[0, "trade_value_usd"] = 101.0
            return values.to_dict("records")
        with tempfile.TemporaryDirectory() as temp:
            path = export_input("gold-test", query_fn=fake_query, directory=temp)
            before = path.read_bytes()
            self.assertEqual(path, export_input("gold-test", query_fn=fake_query, directory=temp))
            self.assertEqual(path.read_bytes(), before)
            state["changed"] = True
            with self.assertRaisesRegex(RuntimeError, "changed|overwrite"):
                export_input("gold-test", query_fn=fake_query, directory=temp)
            self.assertEqual(path.read_bytes(), before)
            state["changed"] = False
            state["move_pointer"] = True
            with self.assertRaisesRegex(RuntimeError, "pointer moved"):
                export_input("gold-test", query_fn=fake_query, directory=temp)


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.protocol = load_protocol()

    def synthetic_splits(self):
        names = self.protocol["feature_names"]
        def rows(n, positives, year):
            records = []
            for i in range(n):
                item = {name: (i % 9 + 1) / 10 for name in names}
                item.update(commodity_code="COFFEE", partner_m49_code=f"{i:03d}",
                            partner_name=str(i), origin_year=year, target_year=year + 2,
                            market_share_loss=int(i < positives), trade_value_usd=100.0 + i,
                            value_share=0.02, partner_rank=i + 1, cr1=0.3,
                            cr5=0.7, hhi=0.12, partner_count=n)
                records.append(item)
            return pd.DataFrame(records)
        return {"train": rows(60, 12, 2017),
                "validation": rows(25, 5, 2019),
                "test": rows(25, 10, 2020)}

    def test_sparse_validation_has_no_champion_or_alerts(self):
        result = fit_and_evaluate(self.synthetic_splits(), self.protocol)
        self.assertEqual(result.metrics["candidate_selection_status"],
                         "DATA_INSUFFICIENT_FOR_MODEL_SELECTION")
        self.assertIsNone(result.metrics["selected_model"])
        self.assertEqual(result.metrics["operational_approval_status"], "DO_NOT_DEPLOY")
        self.assertFalse(any(name in {"flagged", "alert", "predicted_loss"}
                             for name in result.predictions.columns))
        self.assertTrue(result.predictions.not_approved_for_alerting.all())
        self.assertTrue(result.predictions.exploratory_model_score.between(0, 1).all())
        self.assertIn("average_precision_score", result.metrics["pr_auc_definition"])

    def test_test_labels_cannot_change_selection_or_fit(self):
        splits = self.synthetic_splits()
        before = fit_and_evaluate(splits, self.protocol)
        changed = {name: frame.copy() for name, frame in splits.items()}
        changed["test"]["market_share_loss"] = 1 - changed["test"].market_share_loss
        after = fit_and_evaluate(changed, self.protocol)
        for name in ("candidate_selection_status", "selected_model",
                     "training_fingerprints", "threshold_policy"):
            self.assertEqual(before.metrics[name], after.metrics[name])
        pd.testing.assert_frame_equal(
            before.predictions.drop(columns=["market_share_loss"]),
            after.predictions.drop(columns=["market_share_loss"]),
        )

    def test_validation_and_test_features_do_not_fit_transformers(self):
        splits = self.synthetic_splits()
        before = fit_and_evaluate(splits, self.protocol)
        changed = {name: frame.copy() for name, frame in splits.items()}
        feature = self.protocol["feature_names"][0]
        changed["validation"][feature] = 1_000_000.0
        changed["test"][feature] = 2_000_000.0
        after = fit_and_evaluate(changed, self.protocol)
        self.assertEqual(before.metrics["training_fingerprints"],
                         after.metrics["training_fingerprints"])
        self.assertEqual(before.metrics["train_positive_weight"],
                         after.metrics["train_positive_weight"])

    def test_brier_uses_continuous_probabilities_only(self):
        card = scorecard([0, 1], [0.2, 0.8], None, probability=True)
        self.assertAlmostEqual(card["brier"], 0.04)
        self.assertIsNone(scorecard([0, 1], [0.2, 0.8], None,
                                     probability=False)["brier"])
        with self.assertRaisesRegex(ValueError, "probability"):
            scorecard([0, 1], [1.2, 0.8], None, probability=True)

    def test_rolling_folds_disclose_insufficient_support_and_boundary(self):
        retained, _ = source_fixture()
        panel = build_panel(retained, self.protocol)
        folds = rolling_diagnostics(panel, self.protocol)
        self.assertGreater(len(folds), 0)
        for fold in folds:
            self.assertLessEqual(fold["max_train_target_year"], fold["score_origin_year"])
            if fold["train_positive_rows"] < self.protocol["minimum_validation_positives"]:
                self.assertEqual(fold["status"], "DATA_INSUFFICIENT")


class StructuralMonitorTests(unittest.TestCase):
    def setUp(self):
        self.protocol = load_protocol()

    def test_watchlist_is_label_independent_and_deterministic(self):
        retained, _ = source_fixture()
        panel = build_panel(retained, self.protocol)
        lineage = {"gold_batch_id": "gold-test", "input_sha256": "a", "protocol_sha256": "b"}
        first = build_watchlist(build_monitoring_universe(panel, self.protocol, lineage),
                                self.protocol)
        changed = panel.copy()
        changed["market_share_loss"] = 1
        changed["label_status"] = "UNOBSERVED"
        second = build_watchlist(build_monitoring_universe(changed, self.protocol, lineage),
                                 self.protocol)
        pd.testing.assert_frame_equal(first, second)
        shuffled = build_watchlist(build_monitoring_universe(
            panel.sample(frac=1, random_state=17), self.protocol, lineage), self.protocol)
        pd.testing.assert_frame_equal(first, shuffled)
        self.assertEqual(first.origin_year.nunique(), 1)
        self.assertEqual(first.origin_year.iloc[0], int(panel.origin_year.max()))
        self.assertFalse(any("probability" in col or "predicted" in col for col in first.columns))
        for name in ("exposure_value_percentile_within_commodity", "dependency_component",
                     "deterioration_component", "volatility_component",
                     "structural_watch_score"):
            self.assertTrue(first[name].between(0, 1).all())
        self.assertFalse(first.duplicated(["commodity_code", "partner_m49_code", "origin_year"]).any())
        self.assertTrue(first.not_a_forecast.all())
        self.assertTrue(first.reason_1.notna().all())
        high = self.protocol["structural_monitor"]["reason_threshold"]
        for row in first.itertuples(index=False):
            if "High export exposure" in (row.reason_1, row.reason_2, row.reason_3):
                self.assertGreaterEqual(row.exposure_value_percentile_within_commodity, high)

    def test_stress_has_three_explicit_scenarios_and_no_ml_dependence(self):
        retained, _ = source_fixture()
        panel = build_panel(retained, self.protocol)
        universe = build_monitoring_universe(panel, self.protocol,
                                              {"gold_batch_id": "gold-test", "input_sha256": "a",
                                               "protocol_sha256": "b"})
        watch = build_watchlist(universe, self.protocol)
        stress = build_stress(watch, self.protocol)
        self.assertEqual(set(stress.reduction_fraction), {0.2, 0.4, 0.6})
        self.assertEqual(len(stress), 3 * len(watch))
        self.assertTrue(np.allclose(stress.scenario_exposure_usd,
                                    stress.trade_value_usd * stress.reduction_fraction))
        self.assertTrue(stress.scenario_exposure_usd.ge(0).all())
        self.assertTrue(stress.not_expected_loss.all())
        self.assertFalse(any(col in {"expected_loss_usd", "predicted_loss_usd"}
                             for col in stress.columns))


class ArtifactTests(unittest.TestCase):
    def test_versioned_run_content_governance_hashes_and_rerun(self):
        retained, raw = source_fixture()
        source = {"csv_sha256": "a" * 64, "row_count": len(retained),
                  "sql_sha256": "b" * 64, "gold_pointer_generation": 1,
                  "gold_output_snapshots": {"fact_trade_partner": 123},
                  "min_year": 2012, "max_year": 2022}
        source_audit = {"csv_sha256": "c" * 64}
        fixture = GovernanceTests()
        fixture.setUp()
        splits = fixture.synthetic_splits()
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "run"
            with (patch.object(train_module, "load_input", return_value=(retained, source)),
                  patch.object(train_module, "load_source_audit", return_value=(raw, source_audit)),
                  patch.object(train_module, "split_panel", return_value=splits)):
                path, metrics = train_module.run("gold-test", output_dir=target)
                self.assertEqual(path, target)
                self.assertIsNone(metrics["selected_model"])
                self.assertEqual(metrics["operational_approval_status"], "DO_NOT_DEPLOY")
                self.assertEqual(metrics["population_accounting"]["overall"]["raw_source_rows"], len(raw))
                self.assertFalse((path / "risk_register.csv").exists())
                watch = pd.read_csv(path / "market_watchlist.csv")
                universe = pd.read_csv(path / "market_monitoring_universe.csv")
                stress = pd.read_csv(path / "stress_test.csv")
                exploratory = pd.read_csv(path / "exploratory_predictions.csv")
                self.assertEqual(len(universe), metrics["monitoring_universe_rows"])
                self.assertTrue(set(map(tuple, watch[["commodity_code", "partner_m49_code",
                                                       "origin_year"]].to_numpy())).issubset(
                    set(map(tuple, universe[["commodity_code", "partner_m49_code",
                                             "origin_year"]].to_numpy()))))
                self.assertTrue(watch.not_a_forecast.all())
                self.assertEqual(len(stress), 3 * len(watch))
                self.assertTrue(exploratory.not_approved_for_alerting.all())
                self.assertEqual(metrics["artifact_sha256"].keys(),
                                 {name for name in train_module.ARTIFACTS})
                old = (path / "metrics.json").read_bytes()
                path_again, _ = train_module.run("gold-test", output_dir=target)
                self.assertEqual(path_again, target)
                self.assertEqual((path / "metrics.json").read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
