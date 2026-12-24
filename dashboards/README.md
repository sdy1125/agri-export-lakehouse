# Dashboard Metabase

Bộ cấu hình được xuất từ Metabase tại `localhost:3001` ngày 24/12/2026. Mỗi file JSON chứa SQL, kiểu biểu đồ, trục/series, bộ lọc, tab, vị trí và kích thước thẻ. Đây là bản cấu hình đọc từ API của instance đang trình bày.

| Nhóm | Dashboard ID tại máy xuất | Câu hỏi SQL | Tệp cấu hình |
|---|---:|---:|---|
| Sản xuất và thời tiết — My | 6 | 11 | [san_xuat_thoi_tiet.json](exports/san_xuat_thoi_tiet.json) |
| Thương mại và đối tác — Dư | 10 | 18 | [thuong_mai_doi_tac.json](exports/thuong_mai_doi_tac.json) |
| Giá, tồn kho và vĩ mô — Duy | 5 | 26 | [gia_ton_kho_vi_mo.json](exports/gia_ton_kho_vi_mo.json) |
| Hồ sơ nguồn cung KMeans | 15 | 4 | [kmeans.json](exports/kmeans.json) |

Ngày xuất, tên dashboard, số Text card và SHA-256 từng file được lưu trong [manifest.json](exports/manifest.json). Mã ID tham chiếu instance xuất; khi chuyển sang instance khác, đối chiếu database, collection, câu hỏi và tab trước khi ánh xạ lại ID.

## Cách đọc bộ cấu hình

- `dashboard`: tên, mô tả, bộ lọc, collection và tab.
- `cards`: câu hỏi SQL, database ID, loại biểu đồ và `visualization_settings`.
- `dashcards`: bố cục, tab và ánh xạ bộ lọc của từng thẻ; Text card chứa Markdown tại `visualization_settings.text`.

Tìm câu hỏi theo `card_id`, đọc SQL trong `dataset_query.native.query` hoặc `dataset_query.stages[].native`, sau đó đối chiếu `display`, trục và metric trong cấu hình vẽ. Các dashboard nghiệp vụ đọc `iceberg.gold_semantic` qua kết nối Trino đã có. Snapshot dashboard là nguồn đối chiếu cấu hình trình bày ngày xuất.

## Tái tạo câu hỏi và bố cục

Kết nối Metabase tới Trino đang phục vụ Gold. Với từng câu hỏi trong `cards`, tạo Native SQL question từ `dataset_query`, chọn kiểu vẽ theo `display` và áp dụng `visualization_settings`. Tiếp theo tạo các tab, Text card và đặt câu hỏi vào vị trí trong `dashcards`.

Ánh xạ database, collection, card và tab sang ID của instance đích. Các tham số dashboard và `parameter_mappings` xác định bộ lọc nối vào từng câu hỏi. Đối chiếu số câu hỏi và checksum theo manifest sau khi đọc bộ xuất.

Đối với KMeans, SQL trong bản xuất tham chiếu các bảng `iceberg.ml_reporting` và run ID cố định. Dữ liệu reporting và artifact của đúng run phải được chuẩn bị trước khi dùng cấu hình này.
