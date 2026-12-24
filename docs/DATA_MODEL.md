# Galaxy Schema và semantic views

## Galaxy Schema

Gold có 8 Dimension, 8 Fact và 1 Bridge nghiệp vụ. Các Fact dùng chung chiều thời gian, quốc gia và mặt hàng khi phù hợp. Schema và natural key được định nghĩa trong `spark/gold/contracts.py`; scope trong `spark/gold/scope_contract.json`.

| Fact | Grain phân tích và measure chính |
|---|---|
| `fact_production_national` | Quốc gia × mặt hàng × năm × tập quan sát; sản lượng, diện tích thu hoạch, năng suất |
| `fact_production_provincial` | Địa phương × mặt hàng × kỳ × coverage/status × nguồn; diện tích, sản lượng, năng suất |
| `fact_price` | Chuỗi giá × kỳ × địa bàn/nguồn theo contract; giá trị theo tiền tệ và đơn vị của series |
| `fact_trade_total` | Reporter × mặt hàng/sản phẩm × kỳ × flow × scope × nguồn; kim ngạch và lượng |
| `fact_trade_partner` | Reporter × đối tác × kỳ × flow × sản phẩm/scope theo contract; kim ngạch và lượng |
| `fact_weather_daily` | Điểm quan trắc × ngày × tập quan sát; nhiệt độ, mưa, gió, độ ẩm, bức xạ |
| `fact_coffee_stock` | Quốc gia × mặt hàng × niên vụ × scenario × tập quan sát; tồn kho cuối kỳ |
| `fact_macro_indicator` | Quốc gia × chỉ tiêu × kỳ × tập quan sát; giá trị chỉ tiêu |

Grain là ý nghĩa của một dòng dữ liệu; các cột khóa chính xác lấy từ contract và kiểm tra trong `spark/gold/quality.py`.

Các Dimension gồm `dim_period`, `dim_country`, `dim_commodity`, `dim_geography`, `dim_weather_location`, `dim_price_series`, `dim_trade_product`, `dim_macro_indicator`. `bridge_trade_product_commodity` lưu ánh xạ sản phẩm thương mại sang mặt hàng theo quy tắc đã duyệt.

```mermaid
flowchart TB
    P[dim_period] --> F[8 Fact theo nghiệp vụ]
    C[dim_country] --> F
    M[dim_commodity] --> F
    G[dim_geography và dim_weather_location] --> F
    S[dim_price_series và dim_macro_indicator] --> F
    T[dim_trade_product] --> B[bridge_trade_product_commodity]
    B --> M
    T --> F
```

## Ba nhóm semantic view

`iceberg.gold_semantic` là lớp truy cập SQL trên Gold đã công bố. Trong Metabase, bảng và view cùng xuất hiện trong danh sách dữ liệu. Số mục của danh sách này phải được hiểu theo schema/kết nối đang chọn.

| Nhóm view | Vai trò | Ví dụ |
|---|---|---|
| View định tuyến release | Chọn bảng candidate và snapshot của release đang được pointer trỏ tới | `fact_price`, `dim_country`, `fact_trade_partner` |
| View theo scope nghiệp vụ | Cung cấp tập quan sát có điều kiện sử dụng thống nhất | `fact_production_provincial_canonical`, `coffee_stock_actual` |
| View KPI | Ghép chiều và tính chỉ tiêu theo kỳ, đơn vị và scope | `kpi_price_native_by_series`, `kpi_coffee_stock_actual_tonnes`, `kpi_export_value_usd_source_total` |

Mã tạo view nằm tại `_refresh_semantic_views()` trong `spark/gold/publication.py`.

## Cách tính KPI

| Chỉ tiêu | Cách tính |
|---|---|
| Năng suất gộp | Tổng sản lượng của các cặp hợp lệ × 1.000 / tổng diện tích thu hoạch cùng tập |
| Tăng trưởng năm | (Giá trị năm sau / năm trước − 1) × 100%; đối chiếu năm liên tiếp |
| USD/tấn xuất khẩu | Tổng kim ngạch USD / tổng lượng tấn trong cùng tập quan sát |
| CR5 | Tổng kim ngạch năm đối tác lớn nhất / tổng kim ngạch đối tác trong cùng scope |
| Tồn kho quy đổi | Nghìn bao × trọng lượng kg/bao = tấn; giữ niên vụ và scenario |
| Mưa tháng | Tổng mưa ngày tại cùng điểm, kèm số ngày quan sát |
| Giá bình quân năm | Bình quân tháng hợp lệ trong cùng series, tiền tệ và đơn vị |

Các dashboard sử dụng các điều kiện này trong SQL hoặc view; định nghĩa của mỗi chỉ tiêu gắn với phạm vi dữ liệu mà truy vấn chọn.
