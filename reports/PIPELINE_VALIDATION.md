# Kiểm định pipeline và đối soát

## Phạm vi kiểm tra

| Tầng | Nội dung kiểm tra | Bằng chứng |
|---|---|---|
| Bronze | Tệp đọc được, SHA-256, đường dẫn, đối tượng đã lưu và đủ nguồn trong release | Metadata ingestion và Bronze release manifest |
| Silver | Kiểu, giá trị, khóa quan sát, canonical, reference và điều kiện bàn giao Gold | DQ run, manifest và publication pointer Silver |
| Gold | Grain, FK, thời gian hiệu lực, scope, đơn vị và bao phủ nguồn | DQ run, `fact_lineage`, run manifest và pointer Gold |
| Phục vụ | SQL và cấu hình biểu đồ | [Bộ xuất Metabase](../dashboards/exports/manifest.json) |

## Đối soát phát hành ngày 04/11/2026

Số liệu dưới đây thuộc candidate `gold-candidate-20261104-f`, Silver `silver-layered-20261030-1650`, theo hồ sơ phát hành được lưu trong [bảng đối soát](evidence/pipeline/release_20261104.json).

| Chỉ tiêu | Số lượng |
|---|---:|
| Silver canonical WINNER | 710.965 |
| Gold Fact lineage | 710.093 |
| Quan sát giá địa phương ghi nhận trong registry loại trừ | 450 |
| Quan sát NATIONAL_REPORTED ghi nhận trong registry loại trừ | 406 |
| Quan sát tồn kho EU ghi nhận trong registry loại trừ | 16 |
| Gold DQ đạt | 222 |

Đối soát: `710.093 + 450 + 406 + 16 = 710.965`. Mỗi quan sát Silver thuộc tập đã xử lý được nối tới Fact lineage hoặc lý do xử lý trong registry của candidate.

## Kiểm chứng tương đương sau refactor

Hồ sơ [equivalence_summary.json](evidence/pipeline/equivalence_summary.json) ghi batch `gold-87633c89f119ddfbe3342110`, 9.262 dòng input và 149 hồ sơ. Bộ dữ liệu, đặc trưng, lựa chọn k, centroid, silhouette và context trước/sau refactor khớp theo hash; k được chọn là 3. Hồ sơ cũng xác nhận đồ thị DAG và request tương đương, mã nghiệp vụ Gold giữ cùng AST.

[static_checks.json](evidence/pipeline/static_checks.json) ghi compile, Compose config và diff check đạt. Đây là kết quả của lần kiểm chứng refactor được lưu; các log chi tiết nằm cùng thư mục.
