"""Provision three research-only Metabase dashboards for an explicit ML run.

Only Metabase's HTTP API is used; this module never touches its application DB.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from urllib import request


COLLECTION = "ml"
DISCLOSURES = (
    "Phân tích cấu trúc lịch sử, dữ liệu đến năm 2023; ML chưa đủ điều kiện vận hành.",
    "Validation có 5/10 sự kiện dương cần thiết: không có ML champion, alert hay phê duyệt vận hành.",
    "UNOBSERVED là thiếu điều kiện bao phủ dữ liệu, không phải an toàn hay không rủi ro.",
    "Stress là phép tính phơi nhiễm giả định, không phải tổn thất dự báo.",
    "Kết quả không chứng minh quan hệ nhân quả hoặc năng lực thay thế thị trường.",
)
TABLE = "iceberg.ml_research."
COMMODITY = "CASE t.commodity_code WHEN 'COFFEE' THEN 'Cà phê' WHEN 'PEPPER' THEN 'Hồ tiêu' WHEN 'RUBBER' THEN 'Cao su' END"
MODEL = "CASE t.model_id WHEN 'business_rule_baseline' THEN 'Rule nghiệp vụ' WHEN 'logistic_C_0.1' THEN 'Logistic C=0.1' WHEN 'logistic_C_1.0' THEN 'Logistic C=1.0' WHEN 'xgboost_depth_2' THEN 'XGBoost depth=2' WHEN 'xgboost_depth_3' THEN 'XGBoost depth=3' END"
PARTNER = "t.partner_name || ' (' || t.partner_m49_code || ')'"
REASON_COPY = {
    "High export exposure": "Kim ngạch xuất khẩu lớn",
    "High observed market-share volatility": "Thị phần quan sát biến động mạnh",
    "High partner dependency": "Phụ thuộc nhiều vào đối tác",
    "Observed concentration context": "Bối cảnh tập trung thị trường",
    "Observed exposure context": "Bối cảnh phơi nhiễm kim ngạch",
    "Observed share-change context": "Bối cảnh thay đổi thị phần",
    "Observed volatility context": "Bối cảnh biến động quan sát",
    "Recent market-share deterioration": "Thị phần giảm gần đây",
}
SHORT_REASON_COPY = {
    "High export exposure": "Kim ngạch lớn",
    "High observed market-share volatility": "Thị phần biến động",
    "High partner dependency": "Phụ thuộc đối tác",
    "Observed concentration context": "Thị trường tập trung",
    "Observed exposure context": "Có phơi nhiễm",
    "Observed share-change context": "Thị phần đổi",
    "Observed volatility context": "Biến động quan sát",
    "Recent market-share deterioration": "Thị phần giảm",
}


def _reason_value(number):
    cases = " ".join(f"WHEN '{source}' THEN '{target}'"
                     for source, target in REASON_COPY.items())
    return f"CASE t.reason_{number} {cases} ELSE t.reason_{number} END"


def _reason(number):
    return f'{_reason_value(number)} AS "Lý do {number}"'


def _short_reason_value(number):
    cases = " ".join(f"WHEN '{source}' THEN '{target}'"
                     for source, target in SHORT_REASON_COPY.items())
    return f"CASE t.reason_{number} {cases} ELSE t.reason_{number} END"


def _source_sql():
    return _simple('t.gold_batch_id AS "Gold batch", t.run_id AS "Run ID", '
                   "substr(t.input_sha256,1,12) || ' / ' || "
                   "substr(t.protocol_sha256,1,12) || ' / ' || "
                   'substr(t.code_sha256,1,12) AS "Hash input/protocol/code", '
                   't.operational_approval_status AS "Trạng thái"',
                   "market_risk_runs")


def _watchlist_sql():
    reasons = " || '; ' || ".join(_short_reason_value(i) for i in (1, 2))
    return _simple(
        f'{COMMODITY} AS "Mặt hàng", t.priority_rank_within_commodity AS "Hạng", '
        't.partner_name AS "Đối tác", ROUND(t.value_share * 100, 1) AS "Tỷ trọng (%)", '
        'format(\'$%.1fM\', t.exposure_value_usd / 1000000) AS "Phơi nhiễm", '
        'ROUND(t.dependency_component, 2) AS "Phụ thuộc", '
        'ROUND(t.deterioration_component, 2) AS "Suy giảm", '
        f'ROUND(t.volatility_component, 2) AS "Biến động", {reasons} AS "Lý do"',
        "market_risk_watchlist", ("run_id", "commodity_code", "partner_m49_code"),
        "t.commodity_code, t.priority_rank_within_commodity")


def _stress_sql():
    return f'''WITH ranked AS (
      SELECT t.run_id, t.commodity_code, t.partner_m49_code, t.origin_year,
        t.partner_name, t.exposure_value_usd,
        ROW_NUMBER() OVER (ORDER BY t.exposure_value_usd DESC,
                          t.commodity_code, t.partner_m49_code) AS relationship_rank
      FROM {TABLE}market_risk_watchlist t
      WHERE t.run_id = {{{{run_id}}}}
      [[AND t.commodity_code = {{{{commodity_code}}}}]]
      [[AND t.partner_m49_code = {{{{partner_m49_code}}}}]]
    ) SELECT {COMMODITY} || ' – ' || t.partner_name AS "Mặt hàng – Đối tác",
      format('%.0f%%', s.reduction_fraction * 100) AS "Kịch bản",
      ROUND(s.scenario_exposure_usd / 1000000, 2) AS "Phơi nhiễm ($M)"
    FROM ranked t JOIN {TABLE}market_risk_stress_scenarios s
      ON s.run_id=t.run_id AND s.commodity_code=t.commodity_code
      AND s.partner_m49_code=t.partner_m49_code AND s.origin_year=t.origin_year
    WHERE t.relationship_rank <= 5
    ORDER BY t.relationship_rank, s.reduction_fraction'''


def _card(name, sql, display, layout, filters=("run_id",), settings=None,
          description="", defaults=None):
    return {"name": name, "sql": sql, "display": display, "layout": layout,
            "filters": tuple(filters), "settings": settings or {},
            "description": description, "defaults": defaults or {}}


def _box(row, col=0, w=24, h=4):
    return {"row": row, "col": col, "w": w, "h": h}


def _simple(select, source, filters=("run_id",), order="", extra=""):
    where = ["t.run_id = {{run_id}}"]
    if extra:
        where.append("AND " + extra)
    for field in filters:
        if field != "run_id":
            where.append(f"[[AND t.{field} = {{{{{field}}}}}]]")
    sql = f"SELECT {select} FROM {TABLE}{source} t WHERE " + " ".join(where)
    return sql + (" ORDER BY " + order if order else "")


def _line(name, metric, alias, row, col, description):
    return _card(name, _simple(
        f'CAST(t.calendar_year AS VARCHAR) AS "Năm", {COMMODITY} AS "Mặt hàng", {metric} AS "{alias}"',
        "market_risk_concentration_trend", ("run_id", "commodity_code"),
        "t.calendar_year, t.commodity_code"), "line", _box(row, col, 12, 7),
        ("run_id", "commodity_code"),
        {"graph.dimensions": ["Năm", "Mặt hàng"], "graph.metrics": [alias]}, description)


def _text(row, content, col=0, w=24, h=2):
    return {"layout": _box(row, col, w, h), "text": content}


def _scorecard_sql():
    return f'''WITH scores AS (
        SELECT t.model_id,
          MAX(CASE WHEN t.split_name='validation' AND t.metric_name='pr_auc' THEN t.metric_value END) AS val_pr,
          MAX(CASE WHEN t.split_name='test' AND t.metric_name='pr_auc' THEN t.metric_value END) AS test_pr,
          MAX(CASE WHEN t.split_name='test' AND t.metric_name='brier' THEN t.metric_value END) AS test_brier,
          MAX(CASE WHEN t.split_name='test' AND t.metric_name='precision_at_top_10_count' THEN t.metric_value END) AS top_precision,
          MAX(CASE WHEN t.split_name='test' AND t.metric_name='lift_at_top_10_count' THEN t.metric_value END) AS top_lift
        FROM {TABLE}market_risk_model_scorecards t
        WHERE t.run_id = {{{{run_id}}}} [[AND t.model_id = {{{{model_id}}}}]]
        GROUP BY model_id
    ) SELECT {MODEL} AS "Mô hình", ROUND(t.val_pr, 3) AS "Validation PR-AUC",
      ROUND(t.test_pr, 3) AS "Test PR-AUC", CASE WHEN t.test_brier IS NULL THEN 'N/A' ELSE format('%.3f', t.test_brier) END AS "Test Brier",
      ROUND(t.top_precision * 100, 1) AS "Precision@Top 10 (%)", ROUND(t.top_lift, 2) AS "Lift@Top 10",
      'Backtest; không chọn champion' AS "Ghi chú"
    FROM scores t
    ORDER BY CASE t.model_id WHEN 'business_rule_baseline' THEN 1 WHEN 'logistic_C_0.1' THEN 2
      WHEN 'logistic_C_1.0' THEN 3 WHEN 'xgboost_depth_2' THEN 4 ELSE 5 END'''


def dashboard_manifest(run_id):
    """Presentation contract: question, quick conclusion, evidence, limits, action."""
    common = ("run_id", "commodity_code")
    model = ("run_id", "model_id")
    market = ("run_id", "commodity_code", "partner_m49_code")
    banner = DISCLOSURES[0]
    limits = "Phạm vi và giới hạn: " + " ".join(DISCLOSURES[2:])
    specs = [
        {"name": "01 | Tổng quan cấu trúc thị trường xuất khẩu", "filters": common,
         "cards": [
             _card("Mặt hàng có HHI cao nhất năm 2023", f'''SELECT {COMMODITY} AS "Mặt hàng" FROM {TABLE}market_risk_concentration_trend t WHERE t.run_id = {{{{run_id}}}} ORDER BY t.calendar_year DESC, t.hhi DESC, t.commodity_code LIMIT 1''', "scalar", _box(4, 0, 24, 2), description="HHI cao nhất ở năm quan sát cuối là tín hiệu cần theo dõi cấu trúc, không phải dự báo rủi ro."),
             _card("Năm mới nhất", _simple('CAST(t.latest_data_year AS VARCHAR) AS "Năm"', "market_risk_runs"), "scalar", _box(6, 0, 6, 3)),
             _card("Quan hệ đủ feature", _simple('t.monitoring_universe_rows AS "Quan hệ"', "market_risk_runs"), "scalar", _box(6, 6, 6, 3)),
             _card("Quan hệ ưu tiên", _simple('t.watchlist_rows AS "Watchlist"', "market_risk_runs"), "scalar", _box(6, 12, 6, 3)),
             _card("Validation 5/10 · chưa chọn model", _simple('t.validation_positive_support AS "Sự kiện dương"', "market_risk_runs"), "scalar", _box(6, 18, 6, 3)),
             _line("Mức tập trung thị trường theo năm (HHI)", "ROUND(t.hhi * 10000, 1)", "HHI (×10.000)", 9, 0, "HHI cao hơn nghĩa là kim ngạch tập trung vào ít đối tác hơn."),
             _line("Tỷ trọng 5 đối tác lớn nhất theo năm (CR5)", "ROUND(t.cr5 * 100, 1)", "CR5 (%)", 9, 12, "CR5 là tỷ trọng kim ngạch do 5 đối tác lớn nhất nắm giữ."),
             _line("Số đối tác quan sát được theo năm", "t.partner_count", "Số đối tác", 16, 0, "Bối cảnh bao phủ nguồn, không phải bằng chứng mất thị trường."),
             _card("Năm bước chọn dữ liệu nghiên cứu", f'''SELECT CASE t.metric_name WHEN 'raw_source_rows' THEN '1. Nguồn trong phạm vi' WHEN 'input_rows_retained' THEN '2. Value/quantity hợp lệ' WHEN 'eligible_origin_rows' THEN '3. Đủ feature' WHEN 'observed_labeled_rows' THEN '4. Có nhãn quan sát' WHEN 'test_rows' THEN '5. Test lịch sử' END AS "Bước", t.metric_value AS "Số quan sát" FROM {TABLE}market_risk_population_summary t WHERE t.run_id = {{{{run_id}}}} AND t.scope_type = 'OVERALL' AND t.metric_name IN ('raw_source_rows','input_rows_retained','eligible_origin_rows','observed_labeled_rows','test_rows') ORDER BY CASE t.metric_name WHEN 'raw_source_rows' THEN 1 WHEN 'input_rows_retained' THEN 2 WHEN 'eligible_origin_rows' THEN 3 WHEN 'observed_labeled_rows' THEN 4 ELSE 5 END''', "row", _box(16, 12, 12, 7), settings={"graph.dimensions": ["Bước"], "graph.metrics": ["Số quan sát"]}, description="Năm phạm vi khác nhau; test là một tập con, không cộng các bước."),
             _card("Nguồn và phiên bản nghiên cứu", _simple('t.gold_batch_id AS "Gold batch", t.run_id AS "Run ID", substr(t.input_sha256,1,12) AS "Input SHA", substr(t.protocol_sha256,1,12) AS "Protocol SHA", substr(t.code_sha256,1,12) AS "Code SHA", t.latest_data_year AS "Năm dữ liệu cuối", t.operational_approval_status AS "Trạng thái"', "market_risk_runs"), "table", _box(23, 0, 24, 3)),
         ], "texts": [
             _text(0, banner),
             _text(2, "**Câu hỏi:** Mặt hàng nào phụ thuộc nhiều hơn vào một nhóm nhỏ đối tác? Trước khi dùng ML, nhóm kiểm tra mức tập trung thị trường."),
             _text(26, limits, 0, 12, 3),
             _text(26, "**Hành động phân tích tiếp:** Đối chiếu cơ cấu đối tác của Cao su, Hồ tiêu và Cà phê; xem biến động ở đối tác lớn trước khi diễn giải nguyên nhân.", 12, 12, 3),
         ], "banner": banner, "limitations": limits},
        {"name": "02 | Đánh giá mô hình nghiên cứu", "filters": model,
         "cards": [
             _card("Năm phương án nghiên cứu", f'''SELECT COUNT(DISTINCT t.model_id) AS "Phương án" FROM {TABLE}market_risk_model_scorecards t WHERE t.run_id = {{{{run_id}}}} AND t.split_name = 'test' ''', "scalar", _box(6, 0, 6, 3)),
             _card("Sự kiện dương validation", _simple('t.validation_positive_support AS "Sự kiện"', "market_risk_runs"), "scalar", _box(6, 6, 6, 3)),
             _card("Ngưỡng tối thiểu", _simple('t.minimum_validation_positives AS "Ngưỡng"', "market_risk_runs"), "scalar", _box(6, 12, 6, 3)),
             _card("Mô hình được duyệt vận hành", "SELECT 0 AS \"Mô hình được duyệt\" FROM " + TABLE + "market_risk_runs t WHERE t.run_id = {{run_id}}", "scalar", _box(6, 18, 6, 3)),
             _card("So sánh 5 phương án nghiên cứu", _scorecard_sql(), "table", _box(9, 0, 24, 6), model),
             _card("Precision–Recall | backtest lịch sử", f'''WITH points AS (
                 SELECT t.model_id, t.recall, MAX(t.precision) AS precision
                 FROM {TABLE}market_risk_precision_recall_curve t
                 WHERE t.run_id = {{{{run_id}}}} [[AND t.model_id = {{{{model_id}}}}]]
                 GROUP BY t.model_id, t.recall
             ) SELECT t.recall AS "Recall", t.precision AS "Precision", {MODEL} AS "Mô hình"
               FROM points t ORDER BY t.model_id, t.recall''', "line", _box(15, 0, 12, 8), model, {"graph.dimensions": ["Recall", "Mô hình"], "graph.metrics": ["Precision"]}, "Đường bao Precision–Recall của test lịch sử; các điểm cùng Recall lấy Precision cao nhất. Không dùng biểu đồ này để chọn mô hình."),
             _card("Phân bố score theo nhãn test quan sát", f'''SELECT format('%.1f–%.1f', t.score_bin_start, t.score_bin_end) AS "Khoảng score", CASE t.market_share_loss WHEN 1 THEN 'Suy giảm thị phần quan sát' ELSE 'Không suy giảm' END AS "Kết quả quan sát", t.row_count AS "Số quan sát" FROM {TABLE}market_risk_score_distribution t WHERE t.run_id = {{{{run_id}}}} AND t.model_id = {{{{model_id}}}} ORDER BY t.score_bin_index, t.market_share_loss''', "bar", _box(15, 12, 12, 8), model, {"graph.dimensions": ["Khoảng score", "Kết quả quan sát"], "graph.metrics": ["Số quan sát"]}, "Một mô hình qua bộ lọc; chỉ là độ tách nhãn lịch sử.", {"model_id": "business_rule_baseline"}),
             _card("Nguồn và trạng thái mô hình", _simple('t.run_id AS "Run ID", t.candidate_selection_status AS "Trạng thái chọn mô hình", t.operational_approval_status AS "Phê duyệt vận hành"', "market_risk_runs"), "table", _box(23, 0, 24, 3)),
         ], "texts": [
             _text(0, banner),
             _text(2, "**Câu hỏi:** ML có đủ bằng chứng để vượt rule baseline và dùng làm cảnh báo không? **Kết luận:** Chưa chọn mô hình vận hành; validation có 5 sự kiện dương, thấp hơn ngưỡng 10.", h=3),
             _text(26, "**Đọc kết quả đúng:** Rule nghiệp vụ không phải probability. Brier chỉ áp dụng Logistic/XGBoost. Test không dùng chọn mô hình; không phương án nào là champion.", 0, 12, 3),
             _text(26, limits, 12, 12, 3),
             _text(29, "**Hành động phân tích tiếp:** Bổ sung các năm quan sát có coverage tương thích trước khi xem xét lại việc chọn mô hình.", h=2),
         ], "banner": banner, "limitations": limits},
        {"name": "03 | Watchlist cấu trúc và stress giả định", "filters": market,
         "cards": [
             _card("Năm quan sát cuối", _simple('CAST(t.latest_data_year AS VARCHAR) AS "Năm"', "market_risk_runs"), "scalar", _box(6, 0, 6, 3)),
             _card("Quan hệ đủ feature · theo dõi", _simple('t.monitoring_universe_rows AS "Quan hệ"', "market_risk_runs"), "scalar", _box(6, 6, 6, 3)),
             _card("Top ưu tiên mỗi mặt hàng", "SELECT 5 AS \"Đối tác\" FROM " + TABLE + "market_risk_runs t WHERE t.run_id = {{run_id}}", "scalar", _box(6, 12, 6, 3)),
             _card("Kịch bản · 20/40/60%", "SELECT 3 AS \"Kịch bản\" FROM " + TABLE + "market_risk_runs t WHERE t.run_id = {{run_id}}", "scalar", _box(6, 18, 6, 3)),
             _card("Thị phần quan sát × điểm cấu trúc", _simple(f'ROUND(t.value_share * 100, 1) AS "Thị phần (%)", ROUND(t.structural_watch_score, 2) AS "Điểm cấu trúc", {COMMODITY} AS "Mặt hàng", {PARTNER} AS "Đối tác", ROUND(t.exposure_value_usd / 1000000, 2) AS "Phơi nhiễm ($M)", t.priority_rank_within_commodity AS "Hạng", {_reason(1)}, {_reason(2)}, {_reason(3)}', "market_risk_monitoring_universe", market, "t.commodity_code, t.priority_rank_within_commodity"), "scatter", _box(9, 0, 24, 8), market, {"graph.dimensions": ["Thị phần (%)", "Mặt hàng"], "graph.metrics": ["Điểm cấu trúc"]}, "Góc trên phải: quy mô lớn và điểm cấu trúc cao; không phải xác suất mất thị trường."),
             _card("15 quan hệ ưu tiên theo mặt hàng", _watchlist_sql(), "table", _box(17, 0, 24, 8), market, description="Top 5 mỗi mặt hàng; bảng có thể cuộn để đọc đủ 15 dòng."),
             _card("Phơi nhiễm theo kịch bản 20/40/60%", _stress_sql(), "bar", _box(25, 0, 24, 8), market, {"graph.dimensions": ["Mặt hàng – Đối tác", "Kịch bản"], "graph.metrics": ["Phơi nhiễm ($M)"]}, "Chỉ 5 quan hệ có kim ngạch phơi nhiễm lớn nhất; 10 quan hệ khác nằm trong bảng."),
         ], "texts": [
             _text(0, banner),
             _text(2, "**Câu hỏi:** Quan hệ nào cần ưu tiên kiểm chứng thị trường và phơi nhiễm giả định là bao nhiêu? **Kết luận:** Dùng watchlist cấu trúc vì ML chưa đủ dữ liệu để cảnh báo.", h=3),
             _text(33, limits, 0, 12, 3),
             _text(33, "**Hành động phân tích tiếp:** Watchlist là điểm bắt đầu để khảo sát nguyên nhân và xem xét đa dạng hóa; không phải quyết định tự động hoặc kết luận nhân quả.", 12, 12, 3),
         ], "banner": banner, "limitations": limits},
    ]
    specs[2]["cards"].append(_card("Nguồn và phiên bản nghiên cứu", _source_sql(),
                                  "table", _box(19, 0, 24, 2)))
    compact_layouts = (
        (_box(3, 0, 24, 2), *(_box(5, i * 6, 6, 2) for i in range(4)),
         _box(7, 0, 12, 5), _box(7, 12, 12, 5),
         _box(12, 0, 12, 5), _box(12, 12, 12, 5), _box(19, 0, 24, 2)),
        (*(_box(4, i * 6, 6, 2) for i in range(4)), _box(6, 0, 24, 7),
         _box(13, 0, 12, 4), _box(13, 12, 12, 4), _box(20, 0, 24, 2)),
        (*(_box(4, i * 6, 6, 2) for i in range(4)), _box(6, 0, 12, 5),
         _box(11, 0, 24, 5), _box(6, 12, 12, 5), _box(19, 0, 24, 2)),
    )
    text_layouts = (
        [_text(0, banner, h=1),
         _text(1, "**Câu hỏi:** Mặt hàng nào phụ thuộc nhiều hơn vào một nhóm nhỏ đối tác?", h=2),
         _text(17, "**Giới hạn:** Thiếu coverage không có nghĩa là an toàn; HHI và CR5 không chứng minh nguyên nhân.", 0, 12, 2),
         _text(17, "**Bước tiếp:** Kiểm tra các đối tác lớn của Cao su và đối chiếu biến động theo năm.", 12, 12, 2)],
        [_text(0, banner, h=1),
         _text(1, "**Kết luận:** Chưa chọn mô hình vận hành. **Lý do:** Validation chỉ có 5 sự kiện dương, dưới ngưỡng 10.", h=3),
         _text(17, "**Đọc kết quả đúng:** Rule không phải xác suất; Brier không áp dụng cho rule; test không dùng chọn champion.", 0, 12, 2),
         _text(17, "**Giới hạn:** Chưa có ML champion. UNOBSERVED là thiếu coverage, không phải không suy giảm.", 12, 12, 2),
         _text(19, "**Bước tiếp:** Bổ sung các năm quan sát có coverage tương thích rồi đánh giá lại.", h=1)],
        [_text(0, banner, h=1),
         _text(1, "**Câu hỏi:** Quan hệ nào cần ưu tiên kiểm chứng thị trường? **Kết luận:** Dùng watchlist cấu trúc, không dùng ML alert.", h=3),
         _text(16, "**Giới hạn:** Điểm cấu trúc không là xác suất; stress là phơi nhiễm giả định, không phải tổn thất dự báo.", 0, 12, 2),
         _text(16, "**Bước tiếp:** Kiểm chứng nguyên nhân và xem xét đa dạng hóa; không ra quyết định tự động.", 12, 12, 2)],
    )
    for index, spec in enumerate(specs):
        if len(spec["cards"]) != len(compact_layouts[index]):
            raise ValueError("Dashboard card layout count differs")
        for card, box in zip(spec["cards"], compact_layouts[index]):
            card["layout"] = box
            if card["name"].startswith("Nguồn"):
                card["sql"] = _source_sql()
        spec["texts"] = text_layouts[index]
        spec["note"] = "\n\n".join(DISCLOSURES)
    return specs


class MetabaseAPI:
    def __init__(self, key, base=None):
        self.base = (base or os.environ.get("MB_URL", "http://127.0.0.1:3001")).rstrip("/")
        self.key = key

    def call(self, method, path, payload=None):
        headers = {"X-API-Key": self.key, "Content-Type": "application/json"}
        data = json.dumps(payload).encode() if payload is not None else None
        req = request.Request(self.base + path, data=data, headers=headers, method=method)
        with request.urlopen(req, timeout=60) as response:
            return json.load(response)


def _items(payload):
    return payload.get("data", []) if isinstance(payload, dict) else payload


def _database(api):
    matches = [item for item in _items(api.call("GET", "/api/database"))
               if item.get("engine") in ("trino", "starburst")]
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one existing Trino database in Metabase")
    return matches[0]["id"]


def _tags(card, run_id):
    return {field: {"name": field, "display-name": field, "type": "text",
                    **({"required": True, "default": run_id} if field == "run_id" else {}),
                    **({"required": True, "default": card["defaults"][field]}
                       if field in card.get("defaults", {}) else {})}
            for field in card["filters"]}


def _param(field, value):
    return {"type": "category", "target": ["variable", ["template-tag", field]], "value": value}


def _render_for_trino(card, run_id, overrides=None):
    """Bind fixed test values for read-only SQL validation without Metabase auth."""
    values = {"run_id": run_id, **card.get("defaults", {}), **(overrides or {})}
    def optional(match):
        clause = match.group(1)
        tags = re.findall(r"\{\{(\w+)\}\}", clause)
        return clause if all(tag in values for tag in tags) else ""
    sql = re.sub(r"\[\[(.*?)\]\]", optional, card["sql"], flags=re.DOTALL)
    for name, value in values.items():
        sql = sql.replace("{{" + name + "}}", "'" + str(value).replace("'", "''") + "'")
    if "{{" in sql or not sql.lstrip().upper().startswith(("SELECT", "WITH")):
        raise ValueError(f"Unsafe or unbound chart SQL: {card['name']}")
    return sql


def _trino_read(sql):
    url = os.environ.get("ML_TRINO_URL", "http://127.0.0.1:8082/v1/statement")
    headers = {"X-Trino-User": "ml-research-dashboard-check", "X-Trino-Catalog": "iceberg"}
    next_request = request.Request(url, data=sql.encode(), headers=headers)
    rows, columns = [], []
    for _ in range(10000):
        with request.urlopen(next_request, timeout=60) as response:
            page = json.load(response)
        if page.get("error"):
            raise RuntimeError(page["error"]["message"])
        if page.get("columns"):
            columns = [col["name"] for col in page["columns"]]
        rows.extend(page.get("data", []))
        if not page.get("nextUri"):
            return columns, rows
        next_request = request.Request(page["nextUri"], headers=headers)
    raise RuntimeError("Trino pagination did not finish")


def local_dry_run(run_id, specs):
    counts = {}
    for spec in specs:
        for card in spec["cards"]:
            columns, rows = _trino_read(_render_for_trino(card, run_id))
            settings = card["settings"]
            bound = set(settings.get("graph.dimensions", []) +
                        settings.get("graph.metrics", []))
            bound.update(x for x in (settings.get("funnel.dimension"),
                                     settings.get("funnel.metric")) if x)
            if not rows or bound - set(columns):
                raise RuntimeError(f"Empty result or invalid chart binding: {card['name']}")
            counts[card["name"]] = len(rows)
    return {"run_id": run_id, "dashboards": [s["name"] for s in specs],
            "cards": len(counts), "sql_checks": "TRINO_PASS_METABASE_API_NOT_CHECKED",
            "card_rows": counts}


def _dataset(api, db_id, sql, tags, run_id, defaults=None):
    parameters = [_param("run_id", run_id)] + [
        _param(field, value) for field, value in (defaults or {}).items()]
    result = api.call("POST", "/api/dataset", {
        "database": db_id, "type": "native", "native": {"query": sql, "template-tags": tags},
        "parameters": parameters})
    if result.get("error") or result.get("status") not in (None, "completed"):
        raise RuntimeError(f"Metabase native query failed: {str(result.get('error') or result.get('status'))[:300]}")
    if "data" not in result:
        raise RuntimeError("Metabase dataset response missing data")
    return result


def _run_row(api, db_id, run_id):
    sql = ("SELECT run_id, latest_data_year, validation_positive_support, "
           "minimum_validation_positives, operational_approval_status "
           f"FROM {TABLE}market_risk_runs WHERE run_id = {{{{run_id}}}}")
    # Parameter binding is through Metabase's native template tag, not string interpolation.
    data = _dataset(api, db_id, sql, _tags({"filters": ("run_id",)}, run_id), run_id)["data"]
    rows = data.get("rows", [])
    if len(rows) != 1:
        raise RuntimeError("--run-id must identify exactly one published research run")
    return rows[0]


def _ensure_collection(api):
    matches = [item for item in _items(api.call("GET", "/api/collection"))
               if item.get("name") == COLLECTION]
    if len(matches) > 1:
        raise RuntimeError("Duplicate research collections")
    if not matches:
        raise RuntimeError("Expected existing 'ml' collection in Metabase; no new collection created")
    return matches[0]["id"]


def _migrate_shared_card_name(api, items):
    """Name the existing D3 KPI uniquely while preserving its card ID.

    An earlier provisioner gave D1 and D3 separate cards with the same name.
    Identify the D3 card from its dashboard membership before renaming it.
    """
    old_name = "Quan hệ đủ feature"
    new_name = "Quan hệ đủ feature · watchlist"
    matches = [x for x in items if x.get("model") == "card" and x.get("name") == old_name]
    if len(matches) > 1:
        if len(matches) != 2 or any(x.get("name") == new_name for x in items):
            raise RuntimeError("Ambiguous shared KPI cards in research collection")
        dashboard = next((x for x in items if x.get("model") == "dashboard" and
                          x.get("name") == "03 | Watchlist cấu trúc và stress giả định"), None)
        if dashboard is None:
            raise RuntimeError("Cannot identify the watchlist KPI dashboard")
        detail = api.call("GET", f"/api/dashboard/{dashboard['id']}")
        member_ids = {c.get("card_id") for c in detail.get("dashcards", [])}
        target = [x for x in matches if x["id"] in member_ids]
        if len(target) != 1:
            raise RuntimeError("Cannot identify the watchlist KPI card")
        api.call("PUT", f"/api/card/{target[0]['id']}", {"name": new_name})
        target[0]["name"] = new_name


def _migrate_renamed_kpi(api, items):
    renames = (
        ("Validation 5/10 — chưa chọn ML champion", "Validation 5/10 · chưa chọn model"),
        ("Chỉ dùng cho nghiên cứu · 0 mô hình được duyệt", "Mô hình được duyệt vận hành"),
        ("Quan hệ đủ feature · watchlist", "Quan hệ đủ feature · theo dõi"),
        ("Ba kịch bản giả định · 20/40/60%", "Kịch bản · 20/40/60%"),
    )
    for old_name, new_name in renames:
        old = [x for x in items if x.get("model") == "card" and x.get("name") == old_name]
        new = [x for x in items if x.get("model") == "card" and x.get("name") == new_name]
        if not old:
            continue
        if len(old) != 1 or new:
            raise RuntimeError("Ambiguous research KPI rename")
        api.call("PUT", f"/api/card/{old[0]['id']}", {"name": new_name})
        old[0]["name"] = new_name


def _ensure_card(api, collection, db_id, card, run_id, existing):
    name = card["name"]
    body = {"name": name, "description": card["description"] + "\n" + "\n".join(DISCLOSURES),
            "collection_id": collection, "display": card["display"],
            "dataset_query": {"database": db_id, "type": "native", "native": {
                "query": card["sql"], "template-tags": _tags(card, run_id)}},
            "visualization_settings": card["settings"]}
    old = existing.get(name)
    if old:
        api.call("PUT", f"/api/card/{old['id']}", body)
        return old["id"]
    return api.call("POST", "/api/card", body)["id"]


def _mapping(card_id, filters):
    return [{"parameter_id": field, "card_id": card_id,
             "target": ["variable", ["template-tag", field]]} for field in filters]


def _ensure_dashboard(api, collection, spec, card_ids, existing):
    old = existing.get(spec["name"])
    if old:
        dashboard_id = old["id"]
        current = api.call("GET", f"/api/dashboard/{dashboard_id}")
    else:
        dashboard_id = api.call("POST", "/api/dashboard", {
            "name": spec["name"], "collection_id": collection,
            "description": spec["note"]})["id"]
        current = api.call("GET", f"/api/dashboard/{dashboard_id}")
    old_cards = {c.get("card_id"): c["id"] for c in current.get("dashcards", []) if c.get("card_id")}
    old_notes = {(c.get("row"), c.get("col")): c["id"] for c in current.get("dashcards", [])
                 if c.get("card_id") is None}
    layout = []
    for index, note in enumerate(spec["texts"]):
        box = note["layout"]
        layout.append({"id": old_notes.get((box["row"], box["col"]), -100 - index),
                       "card_id": None, "row": box["row"], "col": box["col"],
                       "size_x": box["w"], "size_y": box["h"], "parameter_mappings": [],
                       "visualization_settings": {"virtual_card": {"display": "text"},
                                                  "text": note["text"]}})
    for index, card in enumerate(spec["cards"]):
        cid = card_ids[card["name"]]
        box = card["layout"]
        layout.append({"id": old_cards.get(cid, -index - 2), "card_id": cid,
                       "row": box["row"], "col": box["col"],
                       "size_x": box["w"], "size_y": box["h"],
                       "parameter_mappings": _mapping(cid, card["filters"]),
                       "visualization_settings": {}})
    api.call("PUT", f"/api/dashboard/{dashboard_id}", {
        "name": spec["name"], "collection_id": collection, "description": spec["note"],
        "parameters": [{"id": f, "name": {"run_id": "Run", "commodity_code": "Mặt hàng",
                                            "model_id": "Mô hình hiển thị", "partner_m49_code": "Đối tác"}.get(f, f),
                        "slug": f, "type": "string/="}
                       for f in spec["filters"]], "dashcards": layout})
    return dashboard_id


def _verify_dashboard(api, dashboard, spec, cards):
    detail = api.call("GET", f"/api/dashboard/{dashboard['id']}")
    if detail.get("collection_id") != dashboard.get("collection_id"):
        raise RuntimeError(f"Dashboard collection changed: {spec['name']}")
    for sentence in DISCLOSURES:
        if sentence not in detail.get("description", ""):
            raise RuntimeError(f"Dashboard disclosure absent: {spec['name']}")
    if {p.get("id") for p in detail.get("parameters", [])} != set(spec["filters"]):
        raise RuntimeError(f"Dashboard filter set differs: {spec['name']}")
    dashcards = detail.get("dashcards", [])
    if len(dashcards) != len(spec["cards"]) + len(spec["texts"]):
        raise RuntimeError(f"Dashboard card count differs: {spec['name']}")
    note = [x for x in dashcards if x.get("card_id") is None]
    actual_notes = [x.get("visualization_settings", {}).get("text") for x in note]
    if len(note) != len(spec["texts"]) or sorted(actual_notes) != sorted(x["text"] for x in spec["texts"]):
        raise RuntimeError(f"Dashboard text block differs: {spec['name']}")
    by_id = {x["id"]: name for name, x in cards.items()}
    wanted = {c["name"]: c for c in spec["cards"]}
    seen = set()
    for dashcard in dashcards:
        cid = dashcard.get("card_id")
        if cid is None:
            continue
        name = by_id.get(cid)
        if name not in wanted or name in seen:
            raise RuntimeError(f"Unexpected or duplicate dashboard card: {spec['name']}")
        seen.add(name)
        expected = _mapping(cid, wanted[name]["filters"])
        if dashcard.get("parameter_mappings") != expected:
            raise RuntimeError(f"Filter mapping differs for {name}")
    if seen != set(wanted):
        raise RuntimeError(f"Dashboard missing cards: {spec['name']}")


def _saved_native_sql(saved_card):
    """Metabase versions may return saved native cards in MBQL v2 stages."""
    query = saved_card.get("dataset_query", {})
    if "native" in query:
        return query["native"].get("query")
    stages = query.get("stages", [])
    if len(stages) == 1 and stages[0].get("lib/type") == "mbql.stage/native":
        return stages[0].get("native")
    return None


def provision(api, run_id, mode):
    db_id = _database(api)
    row = _run_row(api, db_id, run_id)
    if row[1] != 2023 or row[2] != 5 or row[3] != 10 or row[4] != "DO_NOT_DEPLOY":
        raise RuntimeError("Published run does not match the frozen 2023/5-of-10 governance disclosure")
    specs = dashboard_manifest(run_id)
    for spec in specs:
        for card in spec["cards"]:
            _dataset(api, db_id, card["sql"], _tags(card, run_id), run_id,
                     card.get("defaults"))
    if mode == "verify":
        collection = next((c for c in _items(api.call("GET", "/api/collection"))
                           if c.get("name") == COLLECTION), None)
        if collection is None:
            raise RuntimeError("Research collection absent")
        items = _items(api.call("GET", f"/api/collection/{collection['id']}/items?limit=1000"))
        wanted_dashboards = {s["name"] for s in specs}
        wanted_cards = {c["name"] for s in specs for c in s["cards"]}
        dashboards = [d for d in items if d.get("model") == "dashboard" and
                      d.get("name") in wanted_dashboards]
        cards = {c["name"]: c for c in items if c.get("model") == "card" and
                 c.get("name") in wanted_cards}
        if (len(dashboards) != 3 or
                {d["name"] for d in dashboards} != wanted_dashboards or
                set(cards) != wanted_cards):
            raise RuntimeError("Research dashboard manifest differs")
        for spec in specs:
            _verify_dashboard(api, next(d for d in dashboards if d["name"] == spec["name"]),
                              spec, cards)
            for card in spec["cards"]:
                actual = api.call("GET", f"/api/card/{cards[card['name']]['id']}")
                if (_saved_native_sql(actual) != card["sql"] or
                        any(actual.get("visualization_settings", {}).get(key) != value
                            for key, value in card["settings"].items()) or
                        actual.get("display") != card["display"]):
                    raise RuntimeError(f"Saved chart contract differs: {card['name']}")
        return {d["name"]: f"{api.base}/dashboard/{d['id']}" for d in dashboards}
    if mode == "dry-run":
        return {"run_id": run_id, "dashboards": [s["name"] for s in specs],
                "cards": sum(len(s["cards"]) for s in specs), "sql_checks": "PASS"}
    collection = _ensure_collection(api)
    items = _items(api.call("GET", f"/api/collection/{collection}/items?limit=1000"))
    _migrate_shared_card_name(api, items)
    _migrate_renamed_kpi(api, items)
    names = [(x.get("model"), x.get("name")) for x in items]
    if len(names) != len(set(names)):
        raise RuntimeError("Duplicate names already exist in research collection")
    existing_cards = {x["name"]: x for x in items if x.get("model") == "card"}
    existing_dashboards = {x["name"]: x for x in items if x.get("model") == "dashboard"}
    result = {}
    for spec in specs:
        card_ids = {card["name"]: _ensure_card(api, collection, db_id, card, run_id, existing_cards)
                    for card in spec["cards"]}
        dashboard_id = _ensure_dashboard(api, collection, spec, card_ids, existing_dashboards)
        result[spec["name"]] = f"{api.base}/dashboard/{dashboard_id}"
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"gold-[a-z0-9_-]+--[0-9a-f]{12}--[0-9a-f]{12}", args.run_id):
        parser.error("--run-id must be an exact Gold/protocol/code research run ID")
    specs = dashboard_manifest(args.run_id)
    if not (args.apply or args.verify) and not os.environ.get("MB_API_KEY"):
        print(json.dumps(local_dry_run(args.run_id, specs), ensure_ascii=False))
        return
    key = os.environ.get("MB_API_KEY")
    if not key:
        parser.error("MB_API_KEY is required for --apply/--verify")
    result = provision(MetabaseAPI(key), args.run_id,
                       "apply" if args.apply else "verify" if args.verify else "dry-run")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
