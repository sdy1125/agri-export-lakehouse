# Lakehouse dữ liệu nông sản xuất khẩu Việt Nam

Hệ thống tổ chức dữ liệu cà phê, hồ tiêu và cao su qua Bronze → Silver → Gold; truy vấn bằng Trino và phân tích trên Metabase. Mô-đun KMeans khai thác Gold để phân nhóm hồ sơ nguồn cung quốc gia theo cửa sổ mười năm.

## Thành phần

| Thành phần | Vai trò | Mã nguồn |
|---|---|---|
| Bronze | Kiểm tra tệp, nhận diện thay đổi bằng SHA-256, lưu phiên bản nguyên bản | `airflow/include/bronze_ingestion/` |
| Silver | Chuẩn hóa quan sát, chọn canonical và công bố release | `spark/silver/`, `spark/jobs/silver/` |
| Gold | Xây Dimension, Bridge, Fact và semantic view theo snapshot | `spark/gold/`, `spark/jobs/gold/` |
| Airflow | Điều phối chuỗi phát hành | `airflow/dags/` |
| Metabase | Dashboard sản xuất, thương mại, giá–tồn kho–vĩ mô | [Cấu hình dashboard](dashboards/README.md) |
| KMeans | Phân nhóm hồ sơ nguồn cung từ Gold Production | [Hướng dẫn ML](ml/README.md) |

## Tài liệu

- [Danh mục tài liệu](docs/README.md).
- [Kiến trúc và công nghệ](docs/ARCHITECTURE.md).
- [Luồng ETL và DFD](docs/ETL.md).
- [Galaxy Schema và semantic views](docs/DATA_MODEL.md).
- [Vận hành Docker và Airflow](docs/OPERATIONS.md).
- [Kết quả kiểm định và thực nghiệm](reports/README.md).
- [Dữ liệu đầu vào: tải, dung lượng, checksum](data/README.md).
- [Ảnh minh chứng](docs/evidence/README.md).

## Khởi động

Tại thư mục gốc repository:

```bash
cp .env.example .env
# Cấu hình thông tin đăng nhập trong .env trước khi chạy.
docker compose up -d --build
docker compose ps
```

Các địa chỉ được khai báo trong Compose: Airflow `localhost:8083`, MinIO Console `localhost:9001`, Trino `localhost:8082`, Metabase `localhost:3000`. Instance Metabase dùng trong bản xuất dashboard ngày 24/12/2026 chạy tại `localhost:3001`; xem [hướng dẫn dashboard](dashboards/README.md).

Để chạy một đợt Bronze → Silver → Gold, trigger DAG `lakehouse_release` trên Airflow hoặc theo [hướng dẫn vận hành](docs/OPERATIONS.md). Dữ liệu nguồn được bàn giao vào `data/raw/` theo [manifest](data/raw_manifest.csv).

## Kiểm tra mã nguồn

```bash
PYTHONPATH=spark:airflow/include python3 -m unittest discover -s tests -t . -v
PYTHONPYCACHEPREFIX=/tmp/tlcn-pycache python3 -m compileall -q spark airflow/dags tests
ml/.venv/bin/python -m unittest discover -s tests/ml -t . -q
docker compose config --quiet
git diff --check
```

Thông tin đăng nhập được truyền qua môi trường. Dữ liệu MinIO và metadata catalog được lưu bằng volume; việc sao lưu cần giữ hai phần cùng trạng thái.
