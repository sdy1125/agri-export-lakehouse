# Duy — XGBoost cho nghiên cứu suy giảm thị phần đối tác

Thư mục này chứa **phần đóng góp riêng của Duy** để ghép vào mô-đun market risk chung sau khi phần dữ liệu của Dư và Logistic của My được đưa lên. Hiện đây là candidate nghiên cứu, **chưa phải pipeline ML hoàn chỉnh hoặc cảnh báo vận hành**.

## File chính

- `xgboost_candidate.py`: tạo XGBoost pipeline với imputer median, cấu hình nhận từ protocol chung và `scale_pos_weight` tính **chỉ từ nhãn train**.
- `test_component.py`: kiểm tra candidate có thể fit trên mẫu nhỏ và class weight đúng theo train.
- `xgboost_analysis.ipynb`: notebook chẩn đoán lịch sử. Notebook đang tham chiếu run đã pin của mô-đun đầy đủ trên nhánh nghiên cứu; không chạy độc lập trên `main` khi chưa có input và artifact tương ứng.
- `requirements.txt`: dependency của môi trường ML dự án.

## Cách kiểm tra phần code này

Từ repository root sau khi cài dependency vào môi trường Python phù hợp:

```bash
python -m unittest discover -s ml/contributions/duy -p 'test_*.py' -v
```

Khi tích hợp, giữ grain `(commodity_code, partner_m49_code, origin_year)`, nguồn Gold đã công bố, nhãn sau hai năm và split theo thời gian của protocol chung. Không dùng nhãn test để fit, chọn model hoặc chọn threshold. Validation hiện chỉ có 5 sự kiện suy giảm, thấp hơn gate 10; vì vậy chưa có champion và trạng thái vận hành là `DO_NOT_DEPLOY`.

Các file `train.py`, `models.py` tích hợp và notebook đầu-cuối đang được giữ trong bộ bàn giao cục bộ. Chúng phụ thuộc phần chung của hai thành viên còn lại nên sẽ được ghép sau, cùng test và review. Không đưa dữ liệu export, artifact run, credential hoặc bản ML giá cũ lên GitHub.
