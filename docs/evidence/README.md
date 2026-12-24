# Minh chứng hệ thống

| Thành phần | Nội dung ảnh/đầu ra cần giữ | Cách lấy |
|---|---|---|
| Airflow | Graph, task và trạng thái của cùng run | Mở DAG/run trên giao diện |
| MinIO | Tệp Bronze phiên bản và vị trí dữ liệu Iceberg | Mở bucket/prefix tương ứng |
| Trino | Schema, view và kết quả SQL | Chụp giao diện hoặc lưu đầu ra CLI |
| Metabase | Dashboard, tab, bộ lọc và biểu đồ | Chụp dashboard sau khi truy vấn hoàn tất |

Mỗi ảnh ghi ngày, dịch vụ, batch/run và chú thích nội dung. Dùng PNG cho ảnh giao diện, TXT cho log terminal, SQL cho truy vấn minh chứng. Sơ đồ thiết kế lưu dưới dạng Mermaid trong tài liệu kiến trúc/ETL và được ghi rõ là sơ đồ.

Bộ cấu hình dashboard đọc trực tiếp từ Metabase ngày 24/12/2026 được lưu tại [dashboards/exports](../../dashboards/exports/manifest.json), gồm SQL, cấu hình vẽ và vị trí thẻ. Bộ này cung cấp bằng chứng metadata riêng với ảnh render.
