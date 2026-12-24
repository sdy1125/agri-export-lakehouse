# Kiến trúc hệ thống

## Luồng tổng thể

```mermaid
flowchart LR
    R[Tệp nguồn và manifest] --> B[Bronze: tệp nguyên bản có phiên bản]
    B --> S[Silver: quan sát chuẩn hóa]
    S --> G[Gold: Dimension, Bridge, Fact]
    G --> V[Semantic views qua Trino]
    V --> M[Metabase]
    V --> X[Input ML local đã ghim snapshot]
    X --> K[KMeans và artifact local]
    K --> N[Notebook]
    A[Airflow] -. điều phối .-> B
    A -. điều phối .-> S
    A -. điều phối .-> G
```

## Vai trò công cụ

| Công cụ | Công việc |
|---|---|
| MinIO | Lưu tệp Bronze và dữ liệu/metadata file của bảng Iceberg |
| Iceberg REST Catalog | Quản lý bảng, schema và snapshot; Spark và Trino dùng chung catalog |
| Spark/PySpark | Chuyển đổi Silver; xây dựng và kiểm tra Gold |
| Airflow | Điều phối phụ thuộc, retry và theo dõi tác vụ |
| PostgreSQL | Lưu metadata vận hành Airflow |
| Trino | Truy vấn bảng Iceberg và semantic view bằng SQL |
| Metabase | Lưu câu hỏi, cấu hình trực quan và dashboard |
| Python/scikit-learn | Tạo hồ sơ mười năm và thực nghiệm KMeans |

## Mạng và trạng thái

Các container gọi nhau bằng tên dịch vụ trên mạng Compose. Cổng trên máy chủ được ánh xạ theo `compose.yaml`. Spark và Trino truy cập MinIO qua giao thức S3 và dùng Iceberg REST Catalog để xác định bảng. Volume giữ dữ liệu MinIO, catalog, PostgreSQL, Trino và Metabase qua các lần khởi động.

Mỗi release lưu batch, snapshot, kết quả kiểm tra và thông tin truy nguyên. Publication pointer chỉ định release được phục vụ; các truy vấn Gold đi qua view gắn snapshot. Xem [thiết kế dữ liệu](DATA_MODEL.md) và [ETL](ETL.md).
