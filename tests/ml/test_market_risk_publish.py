"""Research publication contracts: immutable lineage and derived diagnostics."""

import tempfile
import unittest
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.metrics import precision_recall_curve

from ml.models.market_risk import metabase_publish as publisher
from ml.models.market_risk import train as train_module
from ml.models.market_risk.input import FIELDS
from tests.ml.test_market_risk_v2 import source_fixture, GovernanceTests


class ResearchDerivedTests(unittest.TestCase):
    def test_run_path_must_be_below_outputs_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "runs"
            inside = root / "gold-a" / "version"
            inside.mkdir(parents=True)
            self.assertEqual(publisher.resolve_run_dir(inside, root), inside.resolve())
            with self.assertRaises(ValueError):
                publisher.resolve_run_dir(Path(temp), root)

    def test_missing_artifacts_fail_before_any_sql_client(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "runs"
            run = root / "gold-a" / "version"
            run.mkdir(parents=True)
            with patch.object(publisher, "OUTPUT_ROOT", root):
                with self.assertRaisesRegex(ValueError, "Missing required artifact"):
                    publisher.load_bundle(run)

    def test_existing_complete_run_is_unchanged_and_partial_run_fails(self):
        class FakeClient:
            def __init__(self, existing):
                self.existing = existing
                self.calls = []

            def execute(self, sql):
                self.calls.append(sql)
                if sql.startswith("SHOW SCHEMAS"):
                    return [{"Schema": "ml_research"}]
                if sql.startswith("SHOW TABLES"):
                    return [{"Table": name} for name in publisher.NAMES]
                if "market_risk_runs" in sql:
                    return [{"run_id": "test"}] if self.existing else []
                return [{"run_id": "test"}] if not self.existing else []

        bundle = type("Bundle", (), {"run_id": "test"})()
        complete = FakeClient(True)
        with patch.object(publisher, "verify_published", return_value="VERIFIED"):
            self.assertEqual(publisher.publish(bundle, {}, complete), "UNCHANGED")
        self.assertFalse(any("INSERT" in sql or "CREATE" in sql for sql in complete.calls))
        partial = FakeClient(False)
        with self.assertRaisesRegex(RuntimeError, "Partial prior publish"):
            publisher.publish(bundle, {}, partial)
        self.assertFalse(any("INSERT" in sql or "CREATE" in sql for sql in partial.calls))

    def test_concentration_tie_is_sorted_by_m49(self):
        rows = pd.DataFrame({
            "commodity_code": ["COFFEE"] * 6,
            "partner_m49_code": ["840", "276", "392", "124", "036", "250"],
            "calendar_year": [2020] * 6,
            "trade_value_usd": [50, 50, 20, 10, 10, 10],
        })
        result = publisher.derive_concentration(rows)
        total = 150
        self.assertEqual(result.iloc[0].partner_count, 6)
        self.assertAlmostEqual(result.iloc[0].cr1, 50 / total)
        self.assertAlmostEqual(result.iloc[0].cr5, 140 / total)
        self.assertAlmostEqual(result.iloc[0].hhi,
                               sum((v / total) ** 2 for v in [50, 50, 20, 10, 10, 10]))

    def test_pr_curve_keeps_terminal_null_threshold_for_all_models(self):
        frame = pd.DataFrame({
            "model_id": ["business_rule_baseline", "logistic_C_0.1",
                         "logistic_C_1.0", "xgboost_depth_2", "xgboost_depth_3"] * 4,
            "commodity_code": ["COFFEE"] * 20,
            "partner_m49_code": ["276"] * 20,
            "origin_year": [2020] * 20,
            "market_share_loss": [0] * 5 + [1] * 5 + [0] * 5 + [1] * 5,
            "exploratory_model_score": [0.1] * 5 + [0.2] * 5 + [0.4] * 5 + [1.0] * 5,
        })
        result = publisher.derive_pr_curve(frame)
        self.assertEqual(result.model_id.nunique(), 5)
        for model, group in result.groupby("model_id"):
            expected = frame[frame.model_id == model]
            p, r, t = precision_recall_curve(
                expected.market_share_loss, expected.exploratory_model_score)
            self.assertTrue(np.allclose(group.precision, p))
            self.assertTrue(np.allclose(group.recall, r))
            self.assertEqual(group.score_threshold.isna().sum(), 1)
            self.assertEqual(len(group), len(t) + 1)

    def test_distribution_score_one_is_last_bin(self):
        frame = pd.DataFrame({"model_id": ["m", "m"],
                              "exploratory_model_score": [0.0, 1.0],
                              "market_share_loss": [0, 1]})
        result = publisher.derive_score_distribution(frame)
        self.assertEqual(result.groupby("model_id").row_count.sum().iloc[0], 2)
        self.assertEqual(result[(result.score_bin_index == 9) &
                                (result.market_share_loss == 1)].row_count.iloc[0], 1)

    def test_nested_scorecard_metrics_are_flattened_without_fake_zero(self):
        cards = {"m": {"validation": {"pr_auc": 0.2,
                                    "bootstrap": {"intervals": {"pr_auc": {
                                        "median": 0.21, "lower_95": "INSUFFICIENT_SUPPORT"}}}},
                       "test": {"pr_auc": "INSUFFICIENT_SUPPORT"}}}
        rows = list(publisher._metric_rows(cards))
        by_name = {(r["split_name"], r["metric_name"]): r for r in rows}
        self.assertEqual(by_name[("validation", "bootstrap.intervals.pr_auc.median")]["metric_value"], 0.21)
        insufficient = by_name[("test", "pr_auc")]
        self.assertIsNone(insufficient["metric_value"])
        self.assertEqual(insufficient["metric_text_value"], "INSUFFICIENT_SUPPORT")

    def test_synthetic_run_validates_and_flattens_all_ten_tables(self):
        retained, raw = source_fixture()
        extra = []
        for year in range(2012, 2023):
            pairs = [("250", 55.0), ("356", 65.0)]
            if year == 2020:
                pairs += [("392", 70.0), ("840", 40.0)]
            for partner, value in pairs:
                row = retained.iloc[0].copy()
                row["calendar_year"] = year
                row["partner_m49_code"] = partner
                row["partner_name"] = partner
                row["trade_partner_key"] = f"{year}-{partner}"
                row["trade_value_usd"] = value
                row["trade_quantity_tonnes"] = value / 2
                extra.append(row)
        coffee = pd.concat([retained, pd.DataFrame(extra)], ignore_index=True)[list(FIELDS)]
        all_frames = []
        for code, source in (("COFFEE", "faostat_detailed_trade_matrix_coffee"),
                             ("PEPPER", "faostat_detailed_trade_matrix_pepper"),
                             ("RUBBER", "faostat_detailed_trade_matrix_rubber")):
            part = coffee.copy()
            part["commodity_code"] = code
            part["record_source_code"] = source
            part["trade_partner_key"] = code + "-" + part.trade_partner_key.astype(str)
            all_frames.append(part)
        retained = pd.concat(all_frames, ignore_index=True)
        zero = raw[raw.trade_value_usd.eq(0)].copy()
        raw = pd.concat([retained, zero], ignore_index=True)
        fixture = GovernanceTests()
        fixture.setUp()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            batch = "gold-test"
            source_dir = root / "data" / "export_market_risk" / batch
            source_dir.mkdir(parents=True)
            input_file = source_dir / "partner_trade.csv"
            raw_file = source_dir / "source_audit.csv"
            retained.to_csv(input_file, index=False)
            raw.to_csv(raw_file, index=False)
            input_sha = hashlib.sha256(input_file.read_bytes()).hexdigest()
            raw_sha = hashlib.sha256(raw_file.read_bytes()).hexdigest()
            source = {"csv_sha256": input_sha, "row_count": len(retained),
                      "sql_sha256": "b" * 64, "gold_pointer_generation": 1,
                      "gold_output_snapshots": {"fact_trade_partner": 123},
                      "min_year": 2012, "max_year": 2022}
            (source_dir / "manifest.json").write_text(json.dumps({"gold_batch_id": batch,
                **source}), encoding="utf-8")
            (source_dir / "source_audit_manifest.json").write_text(json.dumps({
                "gold_batch_id": batch, "csv_sha256": raw_sha}), encoding="utf-8")
            protocol_sha = hashlib.sha256((publisher.HERE / "protocol.json").read_bytes()).hexdigest()
            code_sha = train_module.code_digest()
            version = f"{protocol_sha[:12]}-{code_sha[:12]}"
            run = root / "runs" / batch / version
            with (patch.object(train_module, "load_input", return_value=(retained, source)),
                  patch.object(train_module, "load_source_audit", return_value=(raw, {"csv_sha256": raw_sha})),
                  patch.object(train_module, "split_panel", return_value=fixture.synthetic_splits())):
                train_module.run(batch, output_dir=run)
            with (patch.object(publisher, "ML_ROOT", root),
                  patch.object(publisher, "OUTPUT_ROOT", root / "runs")):
                bundle = publisher.load_bundle(run)
                tables = publisher.build_tables(bundle)
                self.assertEqual(len(tables), 10)
                self.assertEqual(len(tables["market_risk_watchlist"]), 15)
                self.assertEqual(len(tables["market_risk_stress_scenarios"]), 45)
                self.assertEqual(tables["market_risk_runs"].selected_model.iloc[0], None)
                (run / "market_watchlist.csv").write_text("corrupted", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    publisher.load_bundle(run)


if __name__ == "__main__":
    unittest.main()
