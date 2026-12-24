# Các job Gold

DAG `gold_build` xây candidate từ release Silver đã công bố:

| Job Airflow | Công việc |
|---|---|
| `resolve_silver` | Xác định Silver batch, policy và snapshot |
| `create_gold_storage` | Chuẩn bị candidate namespace và metadata |
| `build_dimensions_bridge` | Xây tám Dimension và Bridge |
| `build_facts_lineage` | Xây tám Fact và ghi nguồn đóng góp |
| `validate_publish` | Kiểm tra candidate, chuẩn bị semantic view và kích hoạt publication pointer |

Trong luồng đầu cuối, `lakehouse_release` truyền Silver batch dự kiến sang Gold để kiểm tra đúng đầu vào. Để xây một candidate từ Silver đang công bố:

```bash
docker compose exec -T airflow-apiserver airflow dags trigger gold_build
docker compose exec -T airflow-apiserver airflow dags list-runs gold_build -o plain
```

Theo dõi manifest, DQ và pointer trong `gold_meta`; truy vấn dữ liệu phục vụ từ `iceberg.gold_semantic`. Source contract nằm ở `spark/gold/contracts.py` và `scope_contract.json`; kiểm tra ở `quality.py`; publication ở `publication.py`. Xem [mô hình dữ liệu](../DATA_MODEL.md).
