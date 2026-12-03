# Các chỉnh sửa trong phiên bản cải thiện OCR

Phiên bản này giữ nguyên giao diện Streamlit và cấu trúc dự án. Các thay đổi tập trung vào ba phần xử lý chính:

## 1. `modules/image_extract.py`
- Mở rộng phát hiện vùng ảnh bằng cách kết hợp tương phản, độ bão hòa màu và kết cấu cục bộ.
- Giảm phụ thuộc vào giả định ảnh minh họa phải tối hơn nền giấy.
- Nới điều kiện hình dạng để hỗ trợ ảnh bị đường kẻ/chữ chia cắt, đồng thời loại vùng quá lớn gần như bao trọn trang.
- Loại các khung lồng nhau gần như trùng nhau.

Lưu ý: trích xuất ảnh từ ảnh chụp trang báo vẫn là bài toán heuristic; ảnh minh họa rất nhỏ, bị che hoặc có nền giống hệt trang giấy vẫn có thể bị bỏ sót. Cần kiểm tra trên nhiều ảnh thực tế.

## 2. `modules/keyword_tools.py`
- Bổ sung `sự` vào nhóm từ có thể bị cắt ở cuối cụm từ khóa để tránh cụm lỗi kiểu `World Cup Sự`.
- Không thay đổi cơ chế nhận diện thực thể hiện có.

## 3. `modules/search_tool.py`
- Chỉ tính từ khóa là khớp khi có bằng chứng trong tiêu đề, trích đoạn hoặc URL kết quả.
- Không cộng thêm từ khóa chỉ vì từ đó xuất hiện trong truy vấn tìm kiếm.
- Bổ sung điểm ưu tiên nhẹ cho từ khóa xuất hiện trong tiêu đề.
- Giữ RRF làm tín hiệu hỗ trợ xếp hạng, không thay thế bằng thuật toán tìm kiếm mới.

## Kiểm tra đã thực hiện
- `python -m compileall` chạy thành công trên toàn bộ mã nguồn.
- Đã chạy thử `extract_article_images` trên 30 ảnh trong `data/images`; hàm chạy không lỗi.
- Chưa chạy kiểm thử OCR/từ khóa/tìm kiếm end-to-end vì môi trường kiểm tra hiện tại chưa cài `easyocr`, `yake` và `streamlit`.
