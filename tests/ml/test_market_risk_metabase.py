"""Dashboard contract tests, independent of a live Metabase service."""

import unittest
from unittest.mock import Mock

from scripts import metabase_market_risk_dashboards as dashboards


class DashboardContractTests(unittest.TestCase):
    def test_three_dashboards_and_filter_mapping(self):
        specs = dashboards.dashboard_manifest("gold-demo--" + "a" * 12 + "--" + "b" * 12)
        self.assertEqual(len(specs), 3)
        self.assertEqual([set(s["filters"]) for s in specs], [
            {"run_id", "commodity_code"}, {"run_id", "model_id"},
            {"run_id", "commodity_code", "partner_m49_code"}])
        for dashboard in specs:
            self.assertEqual(set(dashboard["filters"]), set().union(
                *(set(c["filters"]) for c in dashboard["cards"])))
            self.assertEqual(dashboard["banner"],
                             "Phân tích cấu trúc lịch sử, dữ liệu đến năm 2023; ML chưa đủ điều kiện vận hành.")
            self.assertIn("UNOBSERVED", dashboard["limitations"])
            self.assertIn("phơi nhiễm giả định", dashboard["limitations"])

    def test_visual_bindings_and_compact_layout(self):
        d1, d2, d3 = dashboards.dashboard_manifest("gold-demo--" + "a" * 12 + "--" + "b" * 12)
        cards = {c["name"]: c for spec in (d1, d2, d3) for c in spec["cards"]}
        hhi = cards["Mức tập trung thị trường theo năm (HHI)"]
        self.assertEqual(hhi["settings"]["graph.dimensions"], ["Năm", "Mặt hàng"])
        self.assertEqual(hhi["settings"]["graph.metrics"], ["HHI (×10.000)"])
        pr = cards["Precision–Recall | backtest lịch sử"]
        self.assertEqual(pr["settings"]["graph.dimensions"], ["Recall", "Mô hình"])
        self.assertEqual(pr["settings"]["graph.metrics"], ["Precision"])
        self.assertNotIn("point_index", pr["sql"].split(" FROM ")[0])
        scatter = cards["Thị phần quan sát × điểm cấu trúc"]
        self.assertEqual(scatter["settings"]["graph.dimensions"][0], "Thị phần (%)")
        self.assertEqual(scatter["settings"]["graph.metrics"], ["Điểm cấu trúc"])
        stress = cards["Phơi nhiễm theo kịch bản 20/40/60%"]
        self.assertEqual(stress["settings"]["graph.metrics"], ["Phơi nhiễm ($M)"])
        self.assertNotIn("origin_year", stress["sql"].split(") SELECT ", 1)[1].split(" FROM ranked", 1)[0])
        for spec in (d1, d2, d3):
            self.assertTrue(any(c["layout"]["w"] == 6 for c in spec["cards"]))
            self.assertTrue(all(c["layout"]["w"] <= 24 for c in spec["cards"]))

    def test_progress_and_scorecard_are_five_presentational_rows(self):
        d1, d2, d3 = dashboards.dashboard_manifest("gold-demo--" + "a" * 12 + "--" + "b" * 12)
        progress = next(c for c in d1["cards"] if c["name"] == "Năm bước chọn dữ liệu nghiên cứu")
        self.assertEqual(progress["display"], "row")
        self.assertIn("raw_source_rows", progress["sql"])
        self.assertIn("test_rows", progress["sql"])
        self.assertIn("metric_name IN", progress["sql"])
        score = next(c for c in d2["cards"] if c["name"] == "So sánh 5 phương án nghiên cứu")
        self.assertIn("MAX(CASE", score["sql"])
        self.assertIn("GROUP BY model_id", score["sql"])
        self.assertIn("CASE WHEN t.test_brier IS NULL THEN 'N/A'", score["sql"])
        stress = next(c for c in d3["cards"] if c["name"] == "Phơi nhiễm theo kịch bản 20/40/60%")
        self.assertIn("ROW_NUMBER()", stress["sql"])
        self.assertIn("relationship_rank <= 5", stress["sql"])
        watch = next(c for c in d3["cards"] if c["name"] == "15 quan hệ ưu tiên theo mặt hàng")
        self.assertNotIn("t.partner_m49_code ||", watch["sql"].split(" FROM ")[0])
        self.assertIn('AS "Lý do"', watch["sql"])

    def test_trino_dry_run_binds_run_without_latest_lookup(self):
        run_id = "gold-demo--" + "a" * 12 + "--" + "b" * 12
        d1, d2, _ = dashboards.dashboard_manifest(run_id)
        rendered = dashboards._render_for_trino(d1["cards"][0], run_id)
        self.assertIn("'" + run_id + "'", rendered)
        self.assertNotIn("{{", rendered)
        distribution = next(c for c in d2["cards"] if c["name"].startswith("Phân bố score"))
        self.assertIn("'business_rule_baseline'", dashboards._render_for_trino(distribution, run_id))
        hhi = next(c for c in d1["cards"] if c["name"].startswith("Mức tập trung"))
        self.assertIn("t.commodity_code = 'COFFEE'", dashboards._render_for_trino(
            hhi, run_id, {"commodity_code": "COFFEE"}))

    def test_presentation_grid_has_no_overlaps_or_long_blank_tail(self):
        specs = dashboards.dashboard_manifest("gold-demo--" + "a" * 12 + "--" + "b" * 12)
        for spec in specs:
            boxes = [card["layout"] for card in spec["cards"]] + [
                note["layout"] for note in spec["texts"]]
            self.assertLessEqual(max(box["row"] + box["h"] for box in boxes), 22)
            occupied = set()
            for box in boxes:
                self.assertLessEqual(box["col"] + box["w"], 24)
                cells = {(row, col)
                         for row in range(box["row"], box["row"] + box["h"])
                         for col in range(box["col"], box["col"] + box["w"])}
                self.assertFalse(cells & occupied, spec["name"])
                occupied |= cells

    def test_no_operational_alert_copy(self):
        data = str(dashboards.dashboard_manifest("gold-demo--" + "a" * 12 + "--" + "b" * 12)).lower()
        for phrase in ("forecasted market loss", "current risk", "predicted loss", "risk probability"):
            self.assertNotIn(phrase, data)

    def test_upsert_reuses_existing_card_and_dashboard_ids(self):
        run_id = "gold-demo--" + "a" * 12 + "--" + "b" * 12
        card = dashboards.dashboard_manifest(run_id)[0]["cards"][0]
        api = Mock()
        self.assertEqual(dashboards._ensure_card(
            api, 9, 3, card, run_id, {card["name"]: {"id": 41}}), 41)
        api.call.assert_called_once()
        self.assertEqual(api.call.call_args.args[:2], ("PUT", "/api/card/41"))
        api.reset_mock()
        api.call.return_value = {"dashcards": [], "id": 11}
        spec = {"name": "research", "filters": ("run_id",), "cards": [card],
                "note": "research disclosure", "texts": []}
        self.assertEqual(dashboards._ensure_dashboard(
            api, 9, spec, {card["name"]: 41}, {"research": {"id": 11}}), 11)
        self.assertEqual([call.args[0] for call in api.call.call_args_list],
                         ["GET", "PUT"])

    def test_existing_shared_kpi_is_renamed_by_dashboard_membership(self):
        items = [
            {"model": "card", "name": "Quan hệ đủ feature", "id": 157},
            {"model": "card", "name": "Quan hệ đủ feature", "id": 173},
            {"model": "dashboard", "name": "03 | Watchlist cấu trúc và stress giả định", "id": 13},
        ]
        api = Mock()
        api.call.return_value = {"dashcards": [{"card_id": 173}]}
        dashboards._migrate_shared_card_name(api, items)
        self.assertEqual(items[0]["name"], "Quan hệ đủ feature")
        self.assertEqual(items[1]["name"], "Quan hệ đủ feature · watchlist")
        api.call.assert_any_call("PUT", "/api/card/173", {"name": items[1]["name"]})

    def test_saved_native_sql_accepts_metabase_stage_format(self):
        sql = "SELECT 1"
        self.assertEqual(dashboards._saved_native_sql({"dataset_query": {
            "stages": [{"lib/type": "mbql.stage/native", "native": sql}]}}), sql)
        self.assertEqual(dashboards._saved_native_sql({"dataset_query": {
            "native": {"query": sql}}}), sql)

    def test_renamed_validation_kpi_preserves_card_id(self):
        items = [{"model": "card", "name": "Validation 5/10 — chưa chọn ML champion", "id": 40}]
        api = Mock()
        dashboards._migrate_renamed_kpi(api, items)
        self.assertEqual(items[0]["name"], "Validation 5/10 · chưa chọn model")
        api.call.assert_called_once_with("PUT", "/api/card/40", {"name": items[0]["name"]})


if __name__ == "__main__":
    unittest.main()
