# Luồng ETL và DFD

ETL gồm đọc dữ liệu, chuyển đổi và ghi kết quả. Các sơ đồ dưới đây mô tả bước thực thi và kho dữ liệu tương ứng.

## Bronze: tiếp nhận tệp

```mermaid
flowchart LR
    R[Tệp trong data/raw] --> M[Đọc và kiểm manifest]
    M --> C[Kiểm CSV/XLSX và SHA-256]
    H[(Lịch sử phiên bản)] --> D[Đối chiếu nội dung]
    C --> D
    D --> U[Ghi vùng tạm và xác minh đối tượng]
    U --> B[(Tệp Bronze bất biến)]
    D --> H
    B --> P[Đối chiếu đủ nguồn và tạo release]
    P --> O[(Bronze release manifest)]
```

`load_manifest` đọc danh mục; `validate_manifest` kiểm đường dẫn và cấu trúc; `select_sources` xác định tập nguồn; `ingest_source` xử lý từng tệp; `summarize` đối chiếu kết quả và tạo release theo cấu hình run. CSV được kiểm UTF-8, header và số dòng; XLSX được kiểm gói workbook. Tệp được nhận diện bằng SHA-256 và lưu nguyên nội dung theo phiên bản.

| Nội dung bàn giao | Xử lý |
|---|---|
| Lần đầu | Tạo phiên bản đầu tiên |
| Nội dung mới | Tạo phiên bản mới, giữ bản cũ |
| Trùng phiên bản hiện hành | Xác minh và dùng lại đối tượng |
| Trùng một phiên bản cũ | Xác minh và phục hồi tham chiếu tới bản đó |

## Silver: chuẩn hóa quan sát

```mermaid
flowchart LR
    B[(Bronze release)] --> I[Đọc manifest và kiểm checksum]
    I --> R[Parser theo nguồn, gắn dòng nguồn]
    R --> T[Chuẩn hóa kỳ, mã, measure và đơn vị]
    T --> O[(silver_stage và silver_core)]
    O --> F[Hoàn thiện tham chiếu và policy]
    F --> C[Chọn canonical có bằng chứng]
    C --> Q[DQ và Gold input smoke]
    Q --> P[Prepare và activate]
    P --> S[(Silver manifest và publication pointer)]
```

Parser nguồn nằm ở `spark/silver/parsers/`, điều phối domain ở `spark/silver/domains.py`. Identity xác định quan sát và khóa nghiệp vụ. Canonical lưu quyết định lựa chọn theo policy; DQ đánh giá dữ liệu trước phát hành. Manifest của Silver ghim các snapshot mà Gold sẽ dùng.

## Gold: xây dựng dữ liệu phân tích

```mermaid
flowchart LR
    S[(Silver đã công bố)] --> R[Resolve pointer và ghim snapshot]
    R --> D[Xây Dimension và Bridge]
    D --> F[Xây Fact và fact_lineage]
    F --> Q[Kiểm grain, FK, scope, đơn vị và đối soát]
    Q --> C[(Candidate và manifest)]
    C --> P[Prepare view và kích hoạt pointer]
    P --> V[(gold_semantic)]
    V --> A[Trino và Metabase]
```

Gold ghép Dimension theo khóa và thời gian hiệu lực, ghi measure theo grain trong contract, đồng thời lưu liên kết Fact → quan sát Silver. Release được kiểm tra xong mới được pointer chọn phục vụ. Xem [Galaxy Schema](DATA_MODEL.md).
