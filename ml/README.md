# Học máy: hồ sơ nguồn cung toàn cầu

KMeans phân nhóm hồ sơ nguồn cung lịch sử của các quốc gia sản xuất cà phê, hồ tiêu và cao su. Đơn vị mô hình là quốc gia × mặt hàng × cửa sổ mười năm. Mục tiêu là so sánh cấu trúc phát triển nguồn cung và vị thế Việt Nam.

## Luồng chạy

```text
Gold Production đã công bố → Trino → production.csv và manifest local
→ kiểm dữ liệu → đặc trưng → chuẩn hóa → KMeans → CSV/JSON versioned
→ notebook và dashboard
```

| File | Công việc |
|---|---|
| `models/global_supply_archetypes/input.py` | Xuất đầu vào, ghim batch/snapshot và kiểm pointer trước/sau |
| `features.py` | DQ và hồ sơ mười năm, CAGR, volatility, share |
| `clustering.py` | Chuẩn hóa, thử k, chọn k và mô tả nhóm |
| `validity.py` | Kiểm ổn định membership bằng lấy mẫu con và jackknife |
| `source_lineage.py` | Bằng chứng và đối chiếu nguồn theo snapshot |
| `train.py` | Điều phối, ghi artifact và xác minh run |
| `protocol.json` | Đặc trưng, cấu hình và tiêu chí cố định |
| `global_supply_archetypes_analysis.ipynb` | Đọc artifact đã xác minh và vẽ phân tích |

## Môi trường và lệnh chạy

Từ gốc repository:

```bash
python3 -m venv ml/.venv
ml/.venv/bin/python -m pip install -r ml/requirements.txt
ml/.venv/bin/python -m ml.models.global_supply_archetypes.input --batch-id <published-gold-batch>
ml/.venv/bin/python -m ml.models.global_supply_archetypes.train --input-dir ml/data/global_supply_archetypes/<published-gold-batch> --source-lineage <pinned-source-lineage.json>
```

Batch lấy từ publication pointer Gold và phải đúng lần xuất mong muốn. Đầu vào local có `production.csv` và `manifest.json`. Dấu vết source-row bổ sung được ghim snapshot theo `source_lineage.py` và truyền qua `--source-lineage`.

Mở notebook bằng môi trường ML với đường dẫn tuyệt đối tới run đã chọn:

```bash
GLOBAL_SUPPLY_ARCHETYPES_RUN_DIR=/absolute/path/to/verified-run ml/.venv/bin/jupyter lab
```

Run lưu dưới thư mục outputs theo batch và hash input/protocol/code. `completion.json` chứa SHA-256 các artifact. Các lần mở phân tích dùng cùng bộ kết quả đã xác minh.

## Đặc trưng và chuẩn hóa

Mô hình dùng sáu đặc trưng: CAGR diện tích thu hoạch; CAGR năng suất; biến động tăng trưởng sản lượng; biến động tăng trưởng năng suất; tỷ trọng sản lượng năm cuối; thay đổi tỷ trọng sản lượng. CAGR sản lượng được lưu để mô tả.

- CAGR = `(cuối/đầu)^(1/9) - 1` cho mười quan sát năm.
- Biến động = độ lệch chuẩn mẫu của chín tăng trưởng log hằng năm.
- Tỷ trọng = sản lượng quốc gia / tổng sản lượng direct-country hợp lệ trong cùng mặt hàng–năm.
- Chuẩn hóa z-score theo từng mặt hàng, rồi StandardScaler toàn tập hồ sơ trước KMeans.

Thử k=2,3,4 với `k-means++`, `n_init=50`, `max_iter=500`, `random_state=42`. Lựa chọn dựa trên protocol, kết hợp chất lượng phân cụm và độ ổn định thành viên. Tên nhóm mô tả trung vị và IQR của các đặc trưng lịch sử.

## Kết quả và cách sử dụng

[Notebook phân tích](models/global_supply_archetypes/global_supply_archetypes_analysis.ipynb) đọc kết quả từ output của run đã chọn để trình bày population, chỉ số lựa chọn và hồ sơ Việt Nam. [Script dashboard](../scripts/metabase_global_supply_archetypes.py) cấu hình các biểu đồ trên Metabase. Diễn giải theo cửa sổ lịch sử và phân biệt đặc điểm trung vị nhóm với từng quốc gia.

## Đưa output lên dashboard

Sau train, truyền đường dẫn output cho `scripts/kmeans_reporting.py --run-dir <run> --mode apply`. Sau khi nạp xong, chạy `scripts/metabase_global_supply_archetypes.py --mode apply` để dựng dashboard từ các bảng đã có. Bước nạp xác minh `completion.json` và ghi kết quả vào Iceberg; bước dashboard chỉ truy vấn SELECT và cấu hình Metabase.

Notebook và bước nạp dữ liệu mặc định chọn run SUCCESS hợp lệ mới nhất trong `ml/models/global_supply_archetypes/outputs/`, theo thời gian hoàn tất (`completion.json`); khi trùng thời gian, dùng thứ tự đường dẫn để chọn ổn định. Run đang ghi tạm hoặc không qua xác minh sẽ không được chọn. Dashboard mặc định chọn bản nạp hợp lệ mới nhất trong `ml/data/global_supply_archetypes/reporting/` và kiểm tra các bảng đã có. Mở notebook từ project; `GLOBAL_SUPPLY_ARCHETYPES_RUN_DIR` chỉ dùng khi muốn chỉ định một run khác trong thư mục outputs. Hình PNG được lưu dưới `outputs/<batch>/figures/<run>/PHAN_TICH_TONG_HOP/`.

Biểu đồ KMeans được định nghĩa trực tiếp trong hàm `dashboard_spec()` của `scripts/metabase_global_supply_archetypes.py`: hai scatter, biểu đồ trung vị và bảng Việt Nam/nước tham chiếu. SQL, màu, bộ lọc và bố cục nằm trong script; không cần file export dashboard.
