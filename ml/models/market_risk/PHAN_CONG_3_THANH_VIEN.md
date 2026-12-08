# Phân công mô-đun market risk cho ba thành viên

## Phạm vi chung

Bài toán là nhận diện **suy giảm mạnh thị phần đối tác xuất khẩu sau hai năm** ở grain `(commodity_code, partner_m49_code, origin_year)`. Đầu vào chỉ là Gold `fact_trade_partner` đã công bố, trong phạm vi FAOSTAT Detailed Trade Matrix, Việt Nam M49 704, `EXPORT`, `PARTNER_MATRIX`, đối tác quốc gia trực tiếp, kỳ năm, cho COFFEE, PEPPER và RUBBER.

Hiện có **hai mô hình học máy** (Logistic Regression, XGBoost) và **một quy tắc nghiệp vụ** làm benchmark. Phân tích cấu trúc thị trường và stress scenario là sản phẩm phân tích độc lập với dự báo ML. Không mô tả quy tắc nghiệp vụ là mô hình thứ ba hoặc là xác suất.

| Thành viên | Phần chịu trách nhiệm chính | Câu hỏi cần trả lời khi thuyết trình |
| --- | --- | --- |
| **Dư** | Đầu vào, panel, nhãn, đối soát population; business rule, watchlist và stress scenario | Dữ liệu nào đủ điều kiện, nhãn được xác định ra sao, đối tác nào đáng theo dõi dựa trên lịch sử? |
| **My** | Logistic Regression, tiền xử lý và kiểm tra khả năng giải thích, chỉ số đánh giá | Mô hình tuyến tính học từ dữ liệu như thế nào và đánh giá nó ra sao? |
| **Duy** | XGBoost, chẩn đoán rolling-origin, điều phối lần chạy và tổng hợp governance | Mô hình phi tuyến có thêm giá trị không, và tại sao hiện chưa được phép phát cảnh báo? |

## 1. Dư — dữ liệu, quy tắc nghiệp vụ và phân tích cấu trúc

**File chính đang có**

- [`export_partner_input.sql`](export_partner_input.sql): xác định tập dữ liệu Gold được đọc. Kiểm tra reporter, flow, scope, loại đối tác, kỳ và ba mặt hàng; không cộng `fact_trade_total` vào partner matrix.
- [`input.py`](input.py): `validate_input`, `verify_pointer`, `export_input`, `load_input`. Giải thích việc kiểm tra publication pointer trước/sau export, kiểm tra grain, lọc value/quantity dương, manifest và SHA-256. Input đã xuất là immutable.
- [`panel.py`](panel.py): `build_panel`, `split_panel`, `build_population_audit`, `summarize_population`. Giải thích công thức `value_share`, `partner_rank`, `CR1`, `CR5`, `HHI`, thay đổi 1–2 năm, hệ số biến thiên ba năm, nhãn tại `t+2`, `UNOBSERVED`, split và các count loại trừ.
- [`watchlist.py`](watchlist.py): `build_monitoring_universe`, `build_watchlist`, `build_stress`. Điểm theo dõi cấu trúc là trung bình bằng nhau của dependency, deterioration và volatility đã chuẩn hóa **trong từng mặt hàng/năm**; kim ngạch là bối cảnh và tie-break. Stress bằng kim ngạch gốc nhân 0,2 / 0,4 / 0,6.
- [`models.py`](models.py), **chỉ phần** `baseline_score`: benchmark có ba điều kiện, mỗi điều kiện góp một phần ba điểm. Đây là heuristic, không phải probability.
- [`market_risk_end_to_end_analysis.ipynb`](market_risk_end_to_end_analysis.ipynb), **phần trình bày** luồng Gold, population, CR1/CR5/HHI, watchlist, stress. Notebook này là file tổng hợp: một người tích hợp cuối cùng, không để ba người sửa đồng thời.

**Bàn giao kiểm chứng**: số dòng nguồn → input retain → origin đủ điều kiện → nhãn quan sát phải khớp `population_audit.csv` và `metrics.json`; không có duplicate forecast grain; thay đổi dữ liệu sau năm gốc không được đổi feature tại năm gốc; watchlist không dùng nhãn hoặc score ML; stress không được gọi là dự báo tổn thất. Các test liên quan nằm ở `tests/ml/test_market_risk.py`, `tests/ml/test_market_risk_v2.py` (input, population, coverage, watchlist, stress) và `tests/ml/test_market_risk_pdf_contract.py` (ranking watchlist, reasons, stress).

## 2. My — Logistic Regression và đánh giá xác suất

**File chính đang có**

- [`models.py`](models.py), **nhánh Logistic** trong `_estimator`, cùng `_fingerprint`, `scorecard`, `bootstrap_ranking`, phần Logistic trong `fit_and_evaluate`. Logistic dùng imputer median và scaler được **fit trên train**, `class_weight="balanced"`, rồi dự đoán xác suất chưa hiệu chỉnh.
- [`protocol.json`](protocol.json), **các mục cần đọc** `feature_names`, `logistic_grid_C`, `minimum_validation_positives`, `splits`, `selection_metric`. Đây là contract dùng chung; mọi thay đổi phải được cả nhóm review trước khi chạy lại.
- [`logistic_regression_analysis.ipynb`](logistic_regression_analysis.ipynb): biểu đồ PR-AUC validation/test, Precision–Recall, phân bố score theo nhãn và chất lượng xếp hạng Top 10. Giải thích rằng các biểu đồ test chỉ chẩn đoán, không dùng để chọn mô hình.
- [`market_risk_end_to_end_analysis.ipynb`](market_risk_end_to_end_analysis.ipynb), **phần nội dung cần cung cấp cho người tích hợp**: so sánh PR-AUC, đường Precision–Recall và phân bố feature theo nhãn thực. Không nhận biểu đồ phân bố feature là hệ số hoặc feature importance của Logistic.

**Bàn giao kiểm chứng**: scaler/imputer chỉ fit từ train; Brier chỉ tính từ xác suất liên tục trong `[0,1]`; PR-AUC đo xếp hạng không phụ thuộc ngưỡng; precision, recall và F1 chỉ có ý nghĩa khi có ngưỡng; không chọn ngưỡng bằng test. Các test liên quan ở `tests/ml/test_market_risk_v2.py` (fit isolation, Brier, support gate) và `tests/ml/test_market_risk_pdf_contract.py` (Top 10 count so với Top 10%).

## 3. Duy — XGBoost, chạy backtest và governance

**File chính đang có**

- [`models.py`](models.py), **nhánh XGBoost** trong `_estimator`, cùng `_fingerprint`, phần XGBoost trong `fit_and_evaluate` và `rolling_diagnostics`. Dùng cấu hình cố định trong protocol; `scale_pos_weight` chỉ tính từ nhãn train. Mỗi rolling fold chỉ dùng nhãn có `target_year <= score_origin_year`.
- [`xgboost_analysis.ipynb`](xgboost_analysis.ipynb): cùng bốn loại biểu đồ như notebook Logistic, giúp so sánh hai họ mô hình trên cùng dữ liệu và cùng định nghĩa metric.
- [`train.py`](train.py): điều phối panel → population audit → hai mô hình → watchlist/stress → artifact; kiểm tra hash và run directory có version, xuất `metrics.json`, `model_governance.json`, `feature_manifest.json`. Trách nhiệm của phần này là **tích hợp**, không thay đổi logic nguồn hoặc nhãn của Dư và không chọn champion dựa trên test.
- [`market_risk_end_to_end_analysis.ipynb`](market_risk_end_to_end_analysis.ipynb): là **chủ file tích hợp cuối**. Nhận nội dung, biểu đồ và diễn giải từ Dư/My; kiểm tra lại hash, count và trạng thái governance trước khi lưu notebook.
- [`README.md`](README.md) và [`DASHBOARD.md`](DASHBOARD.md): mô tả cách chạy, đầu ra thực có và ba dashboard Metabase nghiên cứu đã triển khai. Dashboard không phải hệ thống ML alert được phê duyệt.

**Bàn giao kiểm chứng**: validation có 5 positive, thấp hơn gate 10, vì vậy `selected_model = null`, `candidate_selection_status = DATA_INSUFFICIENT_FOR_MODEL_SELECTION`, `operational_approval_status = DO_NOT_DEPLOY`; không tạo ML alert/risk register. Test PR-AUC của XGBoost không được dùng để đổi quyết định selection. Artifact phải pin Gold batch/input/protocol/code hash và giữ run cũ. Các test liên quan ở `tests/ml/test_market_risk_v2.py` (governance, test-label isolation, rolling fold, versioned rerun).

## Ranh giới khi cùng làm trên repository

1. **Giữ cố định contract chung**: `protocol.json`, `export_partner_input.sql`, grain, label, horizon, split và source scope. Thay đổi các mục này là thay đổi thí nghiệm, cần được ba người đối chiếu và chạy lại toàn bộ; không sửa riêng để làm metric đẹp hơn.
2. **`models.py` hiện gộp hai mô hình và metric chung.** My chỉ sửa nhánh Logistic, Duy chỉ sửa nhánh XGBoost; các hàm `scorecard`, `fit_and_evaluate`, `_rank_metrics` và logic gate là contract chung, để Duy tích hợp sau khi My hoàn tất. Nếu cần tách file khi làm việc song song, tách cơ học thành `baseline.py`, `logistic_model.py`, `xgboost_model.py`, `evaluation.py`, rồi giữ `models.py` làm lớp gọi tương thích; phải chạy regression trước khi coi refactor là xong. Không cần tách chỉ để phục vụ báo cáo.
3. **Không sửa đồng thời notebook đầu cuối.** Dư/My bàn giao biểu đồ hoặc mô tả; Duy tích hợp một lần. Hai notebook chuyên biệt là trách nhiệm riêng của My và Duy.
4. **Không sửa Bronze, Silver, Gold, Airflow, publication pointer hoặc dashboard production.** Mô-đun ML là read-only consumer của Gold. Không ghi đè input immutable hay artifact run cũ; không commit/push nếu chưa có yêu cầu.
5. Chạy test từ root bằng runtime ML của project: `ml/.venv/bin/python -m unittest discover -s tests/ml -t . -v`. Sau tích hợp, kiểm tra notebook đọc đúng run đã pin và `git diff --check`.

## Thứ tự bàn giao đề xuất

`Dư xác nhận input/panel/nhãn và population audit` → `My và Duy kiểm tra hai mô hình trên cùng split` → `Duy tích hợp governance/artifact` → `Dư kiểm chứng watchlist/stress độc lập với ML` → `Duy ghép notebook đầu cuối` → `cả nhóm đối chiếu câu chữ và test`.

Với batch hiện tại, đầu ra có thể trình bày là **phân tích cấu trúc lịch sử và chẩn đoán mô hình thực nghiệm**. Không gọi đó là dự báo hiện thời hoặc hệ thống cảnh báo đã được phê duyệt.
