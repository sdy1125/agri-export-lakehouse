# Kết quả thực nghiệm KMeans

## Run và tập dữ liệu

Kết quả được đối chiếu byte hash từ gói báo cáo `ML_BAO_CAO/KET_QUA_RUN` ngày 24/12/2026. Metadata và bảng kiểm định được lưu tại [evidence/kmeans](evidence/kmeans/manifest.json).

- gold_batch_id: `gold-4b2f4f3971a9e3d74f5d2646`.
- input_sha256: `a88a4f60606456ba84f34b910571996e3b024e255ad586c80f7f807da63cf4f1`.
- protocol_sha256: `64a4110991080c288e55a158831f742876262d7e3a3e4d113709bb2740d13f21`.
- code_sha256: `590fbe8813dd5cbd071eed5c428a6f5bfdea2ce09ce6f87331b5514eb5714557`.
- run_status: `SUCCESS`.
- selected_k: `3`.

Nguồn: FAOSTAT Production đã công bố qua Gold. Cửa sổ 2015–2024, 9.262 dòng nguồn, 1.490 dòng tạo 149 hồ sơ: 77 cà phê, 42 hồ tiêu và 30 cao su. Việt Nam có một hồ sơ cho mỗi mặt hàng.

## Chỉ số các phương án

| k | Inertia | Silhouette | Davies–Bouldin | Calinski–Harabasz | ARI median | ARI P25 |
|---:|---:|---:|---:|---:|---:|---:|
| 2 | 717.6654 | 0.5200 | 1.6553 | 36.1188 | 0.5958 | 0.4833 |
| 3 | 569.9821 | 0.5073 | 1.3774 | 41.4983 | 0.8650 | 0.7898 |
| 4 | 473.4718 | 0.5209 | 1.1119 | 42.9287 | 0.8833 | 0.7975 |

Theo protocol của run, k=3 được chọn. Bootstrap từng nhóm có median Jaccard lần lượt 0,7735; 0,8787; 0,9579. Jackknife cho median Jaccard 1,0 ở cả ba nhóm. Các bảng chi tiết lưu số lần, số thành viên và bằng chứng matching.

## Hồ sơ các nhóm

| Mô tả | Số hồ sơ | Trung vị CAGR sản lượng | Trung vị CAGR diện tích | Trung vị CAGR năng suất |
|---|---:|---:|---:|---:|
| Nhóm có trung vị mở rộng diện tích và tăng tỷ trọng sản lượng | 15 | 10.29% | 10.35% | 1.05% |
| Nhóm có trung vị thu hẹp nguồn cung, biến động cao | 18 | -2.21% | -6.15% | 3.34% |
| Nhóm phổ biến · trung vị tăng trưởng thấp | 116 | 0.37% | 0.28% | 0.06% |

## Việt Nam

| Mặt hàng | Hồ sơ | CAGR sản lượng | CAGR diện tích | CAGR năng suất | Tỷ trọng sản lượng cuối kỳ |
|---|---|---:|---:|---:|---:|
| COFFEE | Trung vị mở rộng | 3.70% | 1.49% | 2.18% | 18.10% |
| PEPPER | Trung vị mở rộng | 4.48% | 4.24% | 0.22% | 28.09% |
| RUBBER | Nhóm phổ biến | 3.05% | 2.20% | 0.84% | 8.95% |

Cà phê Việt Nam có CAGR năng suất cao hơn CAGR diện tích; hồ tiêu có CAGR diện tích cao hơn CAGR năng suất. Cao su Việt Nam có tăng trưởng sản lượng dương và được đặt trong nhóm phổ biến theo sáu đặc trưng chuẩn hóa. Những đối chiếu này mô tả hồ sơ lịch sử trong cửa sổ đã chọn. Tỷ trọng dùng sản lượng Production trong tập direct-country của Gold; nhãn nhóm được đọc cùng số liệu riêng của quốc gia.
