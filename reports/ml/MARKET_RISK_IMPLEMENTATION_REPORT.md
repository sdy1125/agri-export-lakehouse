# Báo cáo kiểm soát mô hình và phân tích cấu trúc thị trường xuất khẩu

**Ngày chạy:** 02/12/2026. **Repository:** `/run/media/sduy/New Volume/TLCN`, nhánh `main`.  
**Kết luận:** Phân tích cấu trúc lịch sử và kịch bản phơi nhiễm đã chạy được. Dữ liệu **không đủ để chọn ML champion**; không có cảnh báo ML được duyệt.

## 1. Nguồn, lineage và phạm vi

Gold pointer generation `16` trỏ tới batch `gold-28ec4fc853722de64cb3fbee`, registry `PUBLISHED`. Input lấy qua `iceberg.gold_semantic` từ snapshot `fact_trade_partner=8342582914185070961` của namespace `gold_candidate_fb52aa2291525ed294ad`; input manifest ghi snapshot các dimension liên quan. Exporter kiểm tra pointer trước và sau cả hai truy vấn.

Phạm vi là Việt Nam M49 `704`, `EXPORT`, `PARTNER_MATRIX`, đối tác trực tiếp `COUNTRY`, kỳ `YEAR`, `AS_PUBLISHED`, `is_canonical=true`, chỉ ba FAOSTAT Detailed Trade Matrix tương ứng COFFEE, PEPPER, RUBBER. Không dùng `fact_trade_total`, UN Comtrade, đối tác aggregate, giá hoặc dữ liệu bên ngoài. Input bất biến có SHA-256 `3f9e8cac407cbbf52511ad3d7c00ae8eb1d9d2936a49d2ee51cde434db2dab82`; bản raw source audit có SHA-256 `66019d559faab8d3f1195cd63bfb4d511b2cb6c572d12324ef8423e9363c7b32`.

Các dòng trong `population_audit.csv` có grain duy nhất **(commodity_code, partner_m49_code, origin_year)**. Mỗi dòng nguồn thuộc đúng một terminal stage. `raw_source_rows`, `input_rows_retained`, `eligible_origin_rows`, `observed_labeled_rows` là các tập lồng nhau theo trình tự; chỉ các terminal stage mới cộng trực tiếp được. Định nghĩa từng stage nằm trong `feature_manifest.json` và `metrics.json`.

## 2. Đối soát population thực tế

| Stage | Tổng | Coffee | Pepper | Rubber |
| --- | ---: | ---: | ---: | ---: |
| Raw source rows | 2.440 | 851 | 1.070 | 519 |
| Loại value hoặc quantity không dương | 15 | 0 | 13 | 2 |
| Input retained | 2.425 | 851 | 1.057 | 517 |
| Loại share gốc dưới 1% | 1.743 | — | — | — |
| Loại thiếu ba năm lịch sử liên tiếp | 183 | — | — | — |
| Eligible origin rows | **499** | 175 | 202 | 122 |
| Target `t+2` vượt năm nguồn cuối | 110 | 42 | 42 | 26 |
| `UNOBSERVED` vì coverage năm đích | **0** | 0 | 0 | 0 |
| Observed labeled origin rows | **389** | 133 | 160 | 96 |
| Purge gap origin 2018 | 59 | 20 | 23 | 16 |
| Train origins 2015–2017 | 163 | 58 | 67 | 38 |
| Validation origin 2019 | 57 | 19 | 23 | 15 |
| Test origins 2020–2021 | 110 | 36 | 47 | 27 |

Reconciliation: `2.440 = 15 + 2.425`; `2.425 = 1.743 + 183 + 499`; `499 = 110 + 0 + 389`; `389 = 59 + 163 + 57 + 110`. Các stage loại trừ cùng cấp không chồng nhau. `OBSERVED + UNOBSERVED` chỉ xét **389 eligible origins có target trong phạm vi**, nên không thể gọi 2.425 dòng input là 2.425 ML labels. Tất cả khóa trong audit đều duy nhất. Số lượng từng stage theo commodity có trong `metrics.json`; dấu `—` ở hai hàng loại trừ chỉ tránh lặp bảng dài, không phải thiếu dữ liệu.

| Split | Positive | Negative | Target year cuối |
| --- | ---: | ---: | ---: |
| Train | 11 | 152 | 2019 |
| Validation | **5** | 52 | 2021 |
| Test | 13 | 97 | 2023 |

Không có `UNOBSERVED` trong current eligible in-range population. Logic vẫn được giữ và kiểm thử bằng fixture có năm đích thiếu coverage. Hai năm cuối 2022–2023 tạo 110 origin đủ feature nhưng chưa có `t+2` trong dữ liệu, nên là `excluded_target_out_of_range`, không phải `UNOBSERVED`.

## 3. Chống leakage và trạng thái mô hình

Protocol dùng train origin 2015–2017, validation 2019, test 2020–2021; origin 2018 là purge gap. Nhãn train mới nhất có target 2019, nằm trong biên thông tin của validation origin 2019. Feature của origin `t` chỉ đọc dữ liệu tại hoặc trước `t`. Imputer, scaler và `scale_pos_weight` chỉ fit từ train. Test không tham gia chọn candidate, threshold hoặc tie-break. PR-AUC là metric ranking độc lập threshold; threshold metrics chỉ xuất hiện khi gate validation qua. Business-rule score là heuristic cố định theo protocol, không phải probability.

**Quality gate:** validation có 5 positive, nhỏ hơn 10. `candidate_selection_status=DATA_INSUFFICIENT_FOR_MODEL_SELECTION`, `selected_model=null`, `data_sufficiency_status=VALIDATION_POSITIVES_BELOW_10`, `operational_approval_status=DO_NOT_DEPLOY`. Không chọn Logistic hoặc XGBoost làm champion. Không chọn threshold classifier và không tạo alert/risk register ML ở run mới.

Các scorecard sau chỉ phục vụ nghiên cứu. PR-AUC dùng `sklearn.average_precision_score`; Brier dùng `predict_proba` liên tục của Logistic/XGBoost. Ranking phá hòa theo score giảm, commodity tăng, M49 tăng, origin year tăng, candidate ID tăng.

| Candidate | Validation PR-AUC | Test PR-AUC | Test Brier | Test precision Top 10 dòng | Test precision Top 10% |
| --- | ---: | ---: | ---: | ---: | ---: |
| Business rule | 0,0829 | 0,1130 | Không áp dụng | 0,1000 | 0,0909 |
| Logistic C=0,1 | 0,1343 | 0,2013 | 0,4264 | 0,0000 | 0,0000 |
| Logistic C=1,0 | 0,2280 | 0,1349 | 0,4209 | 0,0000 | 0,0909 |
| XGBoost depth=2 | 0,1203 | 0,3433 | 0,2144 | 0,4000 | 0,3636 |
| XGBoost depth=3 | 0,1158 | 0,3470 | 0,1836 | 0,4000 | 0,3636 |

Test có 110 dòng: `top_10_count_denominator=10`, `top_10_percent_denominator=11`. Precision là positive trong K dòng điểm cao nhất chia K; recall chia tổng 13 positive; lift chia prevalence 13/110. Khi thiếu một lớp hoặc không có dòng, metric ranking ghi `INSUFFICIENT_SUPPORT`. Các diagnostic này không được dùng để chọn candidate khi gate validation không đạt.

Test PR-AUC XGBoost cao hơn không được dùng để đảo quyết định validation. Brier Logistic C=1,0 cũ **0,42092726359** đã được đối chiếu trực tiếp bằng trung bình `(actual - continuous_score)^2` trên 110 test rows của artifact legacy; score có 110 giá trị khác nhau và không phải quyết định nhị phân. Kết quả cũ đúng về công thức nhưng cho thấy calibration rất kém. Không fit calibration model do validation chỉ có 5 positive; trạng thái `insufficient_support_for_calibration`.

Bootstrap xếp hạng dùng seed 42, resampling phân tầng lớp. Validation bị ghi `INSUFFICIENT_SUPPORT`, không báo interval. Test có 13 positive nên lưu median, khoảng 95% mô tả và số lần resample hợp lệ; interval không dùng chọn model. Rolling-origin năm 2017–2020 được đánh dấu `DATA_INSUFFICIENT` theo support; năm 2021 là `DIAGNOSTIC_ONLY`. Mỗi fold chỉ train trên nhãn có `target_year <= score_origin_year`; OOF/rolling không được gọi là final test độc lập.

## 4. Sản phẩm phân tích chính

`market_monitoring_universe.csv` có **54** quan hệ đối tác đủ feature tại năm quan sát cuối **2023**: Coffee 21, Pepper 21, Rubber 12. `market_watchlist.csv` là Top 5 trong từng mặt hàng: **15** dòng, mỗi mặt hàng 5. Quy tắc chọn: structural score giảm, exposure USD giảm, M49 tăng. Universe có `selection_scope=ALL_ELIGIBLE_LATEST_OBSERVED_ROWS`; watchlist có `selection_scope=TOP_5_PER_COMMODITY`. Dashboard dùng `priority_rank_within_commodity`; rank toàn cục chỉ là technical context, không dùng kết luận Coffee rủi ro hơn Pepper/Rubber.

Công thức **không đổi**: `structural_watch_score = (dependency_component + deterioration_component + volatility_component) / 3`. Component chuẩn hóa trong cùng `(commodity, origin_year)`. Exposure chỉ là context và tie-break, với USD, share và percentile trong mặt hàng. Mỗi dòng có ba reason theo ngưỡng 0,75 hoặc fallback trung tính, kèm `reason_*_source` chứa component, raw feature, raw value, normalized score và điều kiện. Không dùng nhãn `t+2`, ML score hay diễn giải sinh tự do. Structural score là heuristic mô tả phụ thuộc, suy giảm và biến động lịch sử, không phải xác suất, output học máy hoặc dự báo.

`stress_test.csv` có **45** dòng = 15 watchlist rows × 3 kịch bản 20%, 40%, 60%. `scenario_exposure_usd = exposure_value_usd × reduction_fraction`; không có giá trị âm hoặc grain trùng. Mọi dòng ghi `HYPOTHETICAL_EXPOSURE`, `not_a_forecast=true`, `not_expected_loss=true`. Đây là mức phơi nhiễm giả định trên giá trị xuất khẩu quan sát được, không phải tổn thất dự báo.

`exploratory_predictions.csv` có **550** dòng = 110 test origins × 5 candidate scores, tất cả `not_approved_for_alerting=true`; không có cột alert/flag/high risk. `population_audit.csv` có 2.440 dòng, cả hai artifact đều có hash lineage. `model_governance.json` chứa các trạng thái và disclosure. Artifact run cũ có `risk_register.csv` đã chuyển nguyên vẹn vào `outputs/legacy/` và gắn nhãn không dùng làm alert.

## 5. Vấn đề còn lại và mức độ

| Mức độ | Vấn đề | Cách xử lý hiện tại |
| --- | --- | --- |
| **Cao** | Chỉ 5 positive trong validation; lựa chọn model và threshold không đủ cơ sở. | Không chọn champion, không duyệt vận hành, không phát alert. Giữ các scorecard dưới nhãn exploratory. |
| **Cao** | Nguồn partner matrix dừng ở 2023, không có ground truth hoặc feature đối tác hiện thời 2026. | Chỉ trình bày cấu trúc lịch sử 2023 và backtest 2020–2021. Không ghi forecast hiện thời. |
| **Cao** | Chưa có publication vintage/as-of timestamp của các giá trị FAOSTAT lịch sử. | Backtest có thể bị ảnh hưởng bởi số liệu sửa sau năm gốc. Không tuyên bố mô phỏng triển khai thời gian thực hoàn hảo. |
| **Trung bình** | Chất lượng bảng điểm biến động mạnh giữa validation và test; Brier Logistic cao. | Giữ kết quả đầy đủ, bootstrap/rolling chỉ chẩn đoán, không chọn theo test hoặc điều chỉnh grid cho batch này. |
| **Trung bình** | Heuristic 80% median partner count chưa chứng minh mọi trường hợp vắng đối tác là suy giảm kinh tế thật. | Gắn `UNOBSERVED` khi coverage không đạt; ghi rõ phạm vi rule. Current eligible in-range có 0 dòng như vậy. |
| **Thấp** | 15 dòng giá trị/khối lượng không dương không đủ điều kiện panel. | Giữ nguyên Gold, lưu đầy đủ trong raw audit và phân loại terminal stage. |

## 6. Kiểm thử và tái lập

- TDD: test ở đợt trước thất bại lúc đầu do thiếu `rolling_diagnostics`; test đợt PDF này thất bại do thiếu `build_monitoring_universe`. Cả hai đã đạt sau triển khai.
- `PYTHONPATH=spark:airflow/include ml/.venv/bin/python -m unittest discover -s tests -t . -q`: **86 tests OK, 11 skipped**. Traceback Bronze trong output là lỗi giả lập có chủ đích của test.
- `ml/.venv/bin/python -m unittest discover -s tests/ml -t . -q`: **21 tests OK**.
- `PYTHONPYCACHEPREFIX=/tmp/tlcn-pycache ml/.venv/bin/python -m compileall -q ml/models/market_risk tests/ml spark airflow/dags`: **PASS**.
- `docker compose config --quiet`: **PASS**. `git diff --check`: **PASS**.
- Live export + backtest cùng batch: **PASS**. Five CSV grain uniqueness = 0 duplicate; hash artifact khớp `metrics.json`; 54 universe rows, 15 watchlist rows, 45 stress rows, 550 exploratory score rows. Run cùng protocol/code/input trả lại cùng thư mục, không ghi đè; phiên bản code hoặc protocol khác tạo run directory mới.

Lệnh chạy:

```bash
ml/.venv/bin/python -m ml.models.market_risk.input --batch-id gold-28ec4fc853722de64cb3fbee
ml/.venv/bin/python -m ml.models.market_risk.train --batch-id gold-28ec4fc853722de64cb3fbee
```

Run hiện tại: `ml/models/market_risk/outputs/runs/gold-28ec4fc853722de64cb3fbee/a30207ffb698-7fb17e5f3695/`. Input bất biến: `ml/data/export_market_risk/gold-28ec4fc853722de64cb3fbee/`. Legacy output: `ml/models/market_risk/outputs/legacy/`. Các file dưới `ml/` này là artifact cục bộ, bị Git ignore. Không commit/push; không ghi sửa Gold, publication pointer, Bronze, Silver, Airflow hoặc dashboard production.

Hai notebook trực quan hóa được tạo tại `ml/models/market_risk/logistic_regression_analysis.ipynb` và `ml/models/market_risk/xgboost_analysis.ipynb`. Mỗi notebook đọc đúng run đã chốt, xác thực hash prediction và trạng thái governance, rồi vẽ bốn biểu đồ: PR-AUC validation/test, Precision–Recall test, phân bố score theo nhãn quan sát và precision Top 10 dòng/Top 10%. Cả hai đã chạy hoàn chỉnh bằng ML venv; mỗi notebook có bốn biểu đồ nhúng, không có cell lỗi. Biểu đồ test chỉ là chẩn đoán lịch sử, không được dùng chọn mô hình hoặc ngưỡng cảnh báo.

## 7. Kiểm chứng hợp đồng PDF mới

Đợt cập nhật này chỉ chuẩn hóa tên metric ranking, population monitor, chính sách Top 5, rank, reason và stress. Không đổi nguồn, nhãn hai năm, feature/split, grid mô hình, quality gate, Gold pointer hoặc pipeline production. Test mới viết trước implementation và thất bại vì thiếu `build_monitoring_universe`; sau sửa focused test đạt. Full ML suite: **21 tests OK**. Full project suite: **86 tests OK, 11 skipped**. Compile, Compose config và `git diff --check`: **PASS**.

Run active mới `a30207ffb698-7fb17e5f3695` giữ input bất biến. `population_audit.csv` 2.440 dòng; `market_monitoring_universe.csv` 54 dòng; `market_watchlist.csv` 15 dòng; `stress_test.csv` 45 dòng; `exploratory_predictions.csv` 550 dòng. Năm CSV đều không trùng grain tương ứng; tất cả artifact hash khớp manifest trong `metrics.json`. Run trước được giữ nguyên theo hash và không dùng làm contract hiện hành.

Dữ liệu đối tác kết thúc năm 2023. Kết quả không phải dự báo hiện thời năm 2026, không chứng minh quan hệ nhân quả và không đánh giá năng lực thay thế thị trường. Validation chỉ có 5 sự kiện dương, thấp hơn ngưỡng 10 để lựa chọn mô hình. Do đó không có ML champion, không đặt ngưỡng cảnh báo và không phê duyệt vận hành. Các scorecard chỉ là exploratory historical backtest.

## 8. Dọn code không còn dùng

Đã bỏ nhánh tương thích gọi `build_watchlist` trực tiếp từ panel; luồng duy nhất hiện là `build_monitoring_universe` rồi `build_watchlist`. Đã bỏ `exposure_component` không tham gia structural score, policy chọn, reason hoặc stress; exposure USD/share/percentile vẫn được giữ. Đã bỏ cờ CLI `train --export` vì exporter có entrypoint riêng, cùng hai cấu hình ngưỡng/context trùng hoặc không còn được đọc. Các test được cập nhật theo API hiện hành. Đối chiếu run trước và sau: scorecard của mọi candidate, population accounting, 54 universe rows, 15 watchlist rows, 45 stress rows và toàn bộ trạng thái governance không đổi. Hai notebook đã được chạy lại trên run mới, mỗi notebook có bốn biểu đồ và không có cell lỗi. Các run cũ và archive Robusta vẫn được giữ để kiểm toán.

## 9. Notebook phân tích đầu cuối, 05/12/2026

Đã thêm `ml/models/market_risk/market_risk_end_to_end_analysis.ipynb`, chạy bằng `ml/.venv` trên run `a30207ffb698-7fb17e5f3695`. Notebook có 18 cell, **8 hình nhúng và không có cell lỗi**. Nó xác minh hash của toàn bộ artifact, input hash, batch, năm dữ liệu cuối và `DO_NOT_DEPLOY` trước khi vẽ. Các hình gồm: sơ đồ minh họa Gold → Trino → phân tích bằng Python → kết quả → notebook hiện có / Metabase dự kiến; population/split support; CR1/CR5/HHI và số đối tác qua 2012–2023; PR-AUC validation/test; đường Precision–Recall test; phân bố feature origin theo nhãn test (mô tả, không phải feature importance); ma trận structural score × share từng mặt hàng; stress 20/40/60% trên 15 quan hệ watchlist. Bảng cùng hình hiển thị tên đối tác và ba reason đã lưu.

Sơ đồ mở đầu chỉ minh họa luồng từ Gold đến nơi trình bày; khối Metabase viền đứt phản ánh trạng thái khi notebook được tạo. Ba dashboard nghiên cứu hiện đã được triển khai qua `scripts/metabase_market_risk_dashboards.py` tại `localhost:3001/dashboard/11`, `/12`, `/13`; đây không phải hệ thống cảnh báo ML được duyệt. Phần nội dung phía sau ghi rõ nhánh ML (5 positive ở validation, không champion, không cảnh báo) với watchlist và stress độc lập từ observation năm 2023. Không dùng origin 2018 cho train do biên thông tin validation 2019. Biểu đồ feature có nhãn test chỉ dùng để mô tả sau đánh giá, không chọn model. Coverage 80% là quy ước đủ điều kiện quan sát ở cấp mặt hàng-năm; đối tác không có dòng khi năm đích đủ coverage được quy ước bằng 0, điều này chưa chứng minh giao dịch thực sự chấm dứt. File PDF ở đường dẫn macOS `/Users/khoa/Downloads/TLCN_Nhóm4_BaoCao.pdf` không có trong môi trường này; notebook dựa trên yêu cầu và sơ đồ được cung cấp trực tiếp trong hội thoại cùng code/artifact hiện có.
