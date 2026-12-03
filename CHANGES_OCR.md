# Nhật ký cập nhật – OCR báo thể thao (bản cải thiện tiếp theo)

Phiên bản này tiếp tục giữ nguyên giao diện Streamlit và cấu trúc thư mục. Các thay đổi tập trung vào những lỗi xuất hiện trong ảnh test mới.

## 1. `modules/ocr_tools.py`
- Thêm `ocr_best()` để chạy EasyOCR và Tesseract nếu cả hai khả dụng.
- Chấm điểm sơ bộ hai đầu ra dựa trên số từ hợp lệ, từ tiếng Việt/thể thao quen thuộc và tỷ lệ từ hợp lệ; chọn bản có điểm cao hơn.
- Nếu Tesseract hoặc dữ liệu ngôn ngữ tiếng Việt không khả dụng, bỏ qua lỗi đó và tiếp tục bằng EasyOCR.
- Điểm heuristic không phải số đo độ chính xác tuyệt đối; cần tiếp tục đối chiếu với ground truth.

## 2. `modules/image_extract.py`
- Giữ thuật toán phát hiện vùng ảnh hiện có, bổ sung đường dự phòng theo độ tối tương đối so với nền giấy khi ảnh halftone bị nối với chữ hoặc nền.
- Cắt bớt phần chú thích/dòng chữ thưa bên dưới vùng ảnh.
- Thêm bộ lọc entropy và mật độ cạnh để giảm nhận nhầm khối văn bản, mặt bàn hoặc nền bàn phím.

## 3. `modules/keyword_tools.py`
- Khi cụm đối thủ bắt đầu bằng tên quốc gia đã biết (ví dụ `Kazakhstan`) nhưng bị nối thêm một từ ở đầu câu tiếp theo, chỉ giữ lại tên quốc gia chuẩn.

## 4. `app.py`
- Chuyển luồng OCR từ gọi trực tiếp `ocr_easyocr()` sang `ocr_best()`.
- Tăng phiên bản cache xử lý ảnh để tránh tái sử dụng kết quả cũ sau khi cập nhật pipeline.
- Bổ sung loại một số từ chung chung như `nhiều` khỏi nhóm từ khóa ưu tiên.
- Bổ sung từ khóa mô tả quan hệ thi đấu có thật trong OCR (ví dụ `đánh bại Kazakhstan`, `thất bại trước Kazakhstan`) và các chữ viết tắt thể thao nhận diện được như `AVC` để hỗ trợ đạt tối thiểu 5 từ khóa mà không phải lấy từ rác OCR.

## Kiểm tra đã thực hiện trong môi trường làm việc
- `python -m compileall` thành công trên toàn bộ mã nguồn.
- Tách được 1 vùng ảnh từ phần ảnh bài báo nhìn thấy trong ảnh chụp giao diện test.
- Trên 30 ảnh mẫu trong `data/images`, thuật toán trả về ít nhất một vùng ảnh ở 14 ảnh; đã kiểm tra trực quan bảng ảnh ghép và các vùng trả về trong lần kiểm tra này là ảnh minh họa/crop có ảnh, có thể kèm chú thích. Không xem con số 14/30 là accuracy vì bộ dữ liệu chưa có nhãn bounding-box cho ảnh minh họa.
- Đường OCR Tesseract chạy được trên ảnh mẫu `01.jpg` và trả về phần lớn nội dung bài báo. Trong môi trường kiểm tra hiện tại không có EasyOCR, nên chưa kiểm thử trực tiếp việc so sánh hai engine cùng lúc.
- Đã kiểm thử logic cắt tên đối thủ về `Kazakhstan` và logic tạo 5 từ khóa trên chuỗi OCR mẫu.
- Chưa chạy kiểm thử tìm kiếm web end-to-end hoặc đo lại CER/WER; điểm xếp hạng thực tế vẫn cần được xác nhận bằng ảnh test mới.


## Bản cập nhật sau lần test ảnh bóng chuyền
- Lọc dòng OCR nhiễu thêm một lần sau khi hợp nhất kết quả Tesseract, bao gồm các dòng có glyph lạ và mảnh chữ ngắn.
- Bổ sung sửa một số nhầm lẫn OCR có ngữ cảnh thể thao: `that bai` -> `thất bại`, `nhiệu` -> `nhiều`, `Anh: AVC` -> `Ảnh: AVC`.
- Đồng bộ cache của Streamlit lên `v10` ở cả khai báo hàm và chỗ gọi; tránh hiển thị kết quả cache từ phiên bản pipeline cũ.


## Bản sửa chỉ sử dụng EasyOCR
- Gỡ `pytesseract` và toàn bộ pipeline Tesseract khỏi `modules/ocr_tools.py`.
- Chấm chiều ảnh bằng EasyOCR thay cho Tesseract.
- `ocr_best()` gọi trực tiếp `ocr_easyocr()` để giữ tương thích với `app.py`.
- Xóa `pytesseract` khỏi `requirements.txt`.
