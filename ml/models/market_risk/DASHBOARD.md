# Experimental dashboard field contract

Read only the versioned CSV/JSON artifacts in
`ml/models/market_risk/outputs/runs/<batch>/<protocol>-<code>/`. Do not write
them to Gold, a production Metabase database, or an existing production card.
No card is called “Forecasted market loss” while operational approval is
`DO_NOT_DEPLOY`.

| Card | Artifact and grain | Required content |
| --- | --- | --- |
| Data quality and model governance | `metrics.json`, `model_governance.json`; one run | Gold batch, latest observed year, 2,440 raw source rows, 2,425 retained, 499 eligible origins, split positive support, selection and approval states. Show `UNOBSERVED` only for eligible in-range origins. |
| Commodity concentration trend | Immutable validated input/panel; one commodity and origin year | CR1, CR5, HHI and direct-partner count. Do not sum shares across years. |
| Structural market watchlist and exposure | `market_monitoring_universe.csv` (54 current rows) and selected `market_watchlist.csv` (15 current rows); one commodity, partner and observed origin year | Show Top 5 within each commodity using `priority_rank_within_commodity`. Display observed exposure, components, three reasons and scope. The global rank is technical context only. No ML probability. |
| Stress scenarios | `stress_test.csv`; one watchlist row and scenario fraction | 20%, 40%, 60% hypothetical value reduction and `scenario_exposure_usd`. |

The optional `exploratory_predictions.csv` is for research QA only. It has no
alert flag and every row says `not_approved_for_alerting=true`. Do not turn
the historical scores into operational warning cards.

Ranking labels must distinguish `precision_at_top_10_count` (10 scored test
rows) from `precision_at_top_10_percent` (11 scored test rows). Both are
exploratory diagnostics. Structural watch score is an equal-weight historical
heuristic, not an ML probability or a forecast.

**Copy tiếng Việt bắt buộc:**

> Kết quả là phân tích cấu trúc lịch sử, không phải dự báo hiện thời.

> UNOBSERVED là thiếu điều kiện bao phủ dữ liệu, không phải an toàn hay không rủi ro.

> Stress scenario là phép tính phơi nhiễm giả định.

> Kết quả không chứng minh quan hệ nhân quả hoặc khả năng thay thế thị trường.

> Validation chỉ có 5 sự kiện dương, dưới ngưỡng 10 để chọn mô hình. Không có ML champion, ngưỡng cảnh báo hoặc phê duyệt vận hành.

> Monitoring universe gồm mọi quan hệ đủ feature tại năm quan sát gần nhất; watchlist là Top 5 theo từng mặt hàng. Exposure và M49 chỉ phá hòa theo quy tắc cố định.

## Research-only Metabase publication

The publisher validates one explicitly named immutable run and appends flat
tables to `iceberg.ml_research`. Its default mode does not contact Trino:

```bash
ml/.venv/bin/python -m ml.models.market_risk.metabase_publish --run-dir ml/models/market_risk/outputs/runs/<batch>/<protocol>-<code> --dry-run
ml/.venv/bin/python -m ml.models.market_risk.metabase_publish --run-dir ml/models/market_risk/outputs/runs/<batch>/<protocol>-<code> --apply
ml/.venv/bin/python -m ml.models.market_risk.metabase_publish --run-dir ml/models/market_risk/outputs/runs/<batch>/<protocol>-<code> --verify
```

The separate Metabase provisioner requires the exact derived run ID and an
API key for live operations. It uses the existing Trino connection, adds
three dashboards to the existing `ml` collection on `localhost:3001`, and never writes the Metabase
application database directly:

```bash
MB_API_KEY=<key> ml/.venv/bin/python scripts/metabase_market_risk_dashboards.py --run-id <batch>--<protocol12>--<code12> --apply
MB_API_KEY=<key> ml/.venv/bin/python scripts/metabase_market_risk_dashboards.py --run-id <batch>--<protocol12>--<code12> --verify
```

Dashboard 01 filters run and commodity; dashboard 02 filters run and model;
dashboard 03 filters run, commodity and partner. The run parameter is mapped
to every card. Model scorecards and curves are historical research diagnostics.
The watchlist and stress charts use observed structure, independent of ML
labels or score. `DO_NOT_DEPLOY` remains visible in the dashboards.

Publication requires an explicitly provided run directory. If no run or API
key is supplied, no live research table or Metabase object is created.
