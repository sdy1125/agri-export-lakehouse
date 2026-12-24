# Dữ liệu đầu vào

Danh mục xử lý chính thức là [raw_manifest.csv](raw_manifest.csv). Các tệp nguồn nằm dưới `data/raw/` theo đường dẫn tương đối trong manifest. [drive_manifest.csv](drive_manifest.csv) ánh xạ tệp được bàn giao trên Drive sang thư mục local.

## Tải dữ liệu

Từ repository, với PowerShell và quyền truy cập bộ dữ liệu:

```powershell
pwsh -File ./scripts/download_drive_data.ps1
```

Sau khi tải, đối chiếu từng `relative_path` trong `raw_manifest.csv`. Công cụ tải và quy trình ingestion được chạy thành hai bước; Bronze tiếp nhận từ thư mục local đã hoàn tất bàn giao.

## Danh mục, dung lượng và checksum

[inventory.csv](inventory.csv) lưu dataset ID, đường dẫn, định dạng, dung lượng và SHA-256 của các tệp trong manifest tại ngày 24/12/2026. [inventory_summary.json](inventory_summary.json) ghi tổng số tệp và dung lượng.

SHA-256 dùng để đối chiếu đúng nội dung tệp; cùng tên có nội dung khác sẽ có mã kiểm tra khác. Bronze xác minh nội dung trước ghi và khi dùng lại phiên bản đã lưu. Thông tin release giữ mối liên hệ dataset → phiên bản tệp → kết quả xử lý.

| Nhóm nguồn | Nội dung |
|---|---|
| FAOSTAT | Sản xuất, giá năm/tháng, ma trận đối tác và thương mại tổng |
| UN Comtrade | Quan sát thương mại năm/tháng |
| World Bank | Pink Sheet và WDI |
| NASA POWER | Thời tiết theo ngày |
| Nguồn địa phương | Diện tích, sản lượng, giá và tồn kho |
