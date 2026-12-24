# Vận hành

## Khởi động dịch vụ

Chạy tại repository chứa `compose.yaml`:

```bash
cp .env.example .env
# Điền thông tin đăng nhập trong .env.
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose exec -T airflow-apiserver airflow dags list-import-errors
```

Khi máy đổi đường dẫn repository, chạy Compose từ đường dẫn mới để các bind mount trỏ đúng thư mục cấu hình. Giữ các volume đang dùng khi tạo lại container.

## Chạy pipeline

Trên Airflow, mở DAG `lakehouse_release`, bật trạng thái hoạt động và chọn Trigger DAG. Tương đương qua CLI:

```bash
docker compose exec -T airflow-apiserver airflow dags trigger lakehouse_release
docker compose exec -T airflow-apiserver airflow dags list-runs lakehouse_release -o plain
```

DAG điều phối có lịch mặc định `@daily`, cấu hình qua `LAKEHOUSE_RELEASE_SCHEDULE`. Các DAG Bronze, Silver và Gold được gọi theo thứ tự và chờ kết quả. Dữ liệu mới được bàn giao vào `data/raw/`; công cụ tải Drive chạy riêng trước ingestion.

## Kiểm tra phát hành

| Tầng | Đối tượng cần xem |
|---|---|
| Bronze | Kết quả từng dataset, SHA-256, trạng thái và release manifest |
| Silver | DQ, Gold input smoke, manifest snapshot và `silver_meta.publication_pointer` |
| Gold | DQ, Fact lineage, run manifest và `gold_meta.publication_pointer` |
| Phục vụ | Truy vấn view qua Trino và mở dashboard bằng kết nối hiện có |

```bash
docker compose exec -T trino trino --execute 'SHOW SCHEMAS FROM iceberg'
docker compose exec -T trino trino --execute 'SHOW TABLES FROM iceberg.gold_semantic'
docker compose exec -T trino trino --execute 'SELECT * FROM iceberg.gold_meta.publication_pointer'
docker compose logs --tail 50 trino
```

## Tái lập và sao lưu

Lưu batch ID, manifest, snapshot, policy và thông tin mã xử lý của lần chạy. Dùng một bộ snapshot nhất quán khi đối soát. Bản sao lưu gồm dữ liệu MinIO và metadata catalog tương ứng; PostgreSQL và Metabase có trạng thái vận hành riêng cần lưu cùng cấu hình triển khai.

Hướng dẫn theo tầng: [Silver](silver/RUNBOOK.md), [Gold](gold/RUNBOOK.md), [script dashboard](../scripts/metabase_global_supply_archetypes.py), [ML](../ml/README.md).
