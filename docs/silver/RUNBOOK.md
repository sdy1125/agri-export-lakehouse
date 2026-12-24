# Các job Silver

DAG `silver_release` nhận `bronze_release_id` và thực hiện tuần tự:

| Job | Công việc |
|---|---|
| `foundation` | Chuẩn bị namespace và bảng Silver |
| `backfill` | Đọc release Bronze, parse và ghi quan sát có lineage |
| `repair_metadata` | Đồng bộ metadata xử lý và nguồn |
| `reconcile_weather_units` | Đối chiếu đơn vị thời tiết theo quy tắc nguồn |
| `refs` | Hoàn thiện danh mục tham chiếu |
| `policy` | Ghi phiên bản policy |
| `canonical` | Chọn quan sát theo policy và lưu quyết định |
| `validate` | Kiểm tra chất lượng dữ liệu |
| `gold_smoke` | Kiểm tra điều kiện bàn giao cho Gold |
| `prepare` | Ghim snapshot và chuẩn bị manifest phát hành |
| `activate` | Kích hoạt release qua publication pointer |

Chạy đầu cuối theo [hướng dẫn vận hành](../OPERATIONS.md). Khi xử lý riêng một dataset trong một Bronze release đã xác minh:

```bash
docker compose exec -T airflow-apiserver airflow dags trigger silver_release \
  --conf '{"bronze_release_id":"bronze-REPLACE_WITH_VERIFIED_RELEASE","dataset_id":"world_bank_wdi"}'
```

Batch đang phục vụ được xác định bởi `silver_meta.publication_pointer`; các snapshot đầu vào Gold được lấy từ manifest của batch đó. Mã chuyển đổi ở `spark/silver/`; entrypoint job ở `spark/jobs/silver/`.
