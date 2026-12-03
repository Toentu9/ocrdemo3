"""Tách các hình ảnh minh họa (ảnh chụp, ảnh sự kiện...) ra khỏi ảnh bài báo đầu vào."""
import cv2
import numpy as np

_WORK_WIDTH = 900


def _find_photo_boxes(gray: np.ndarray, bgr_small: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Tìm vùng ảnh bằng kết hợp tương phản, màu sắc và kết cấu.

    Không giả định ảnh minh họa luôn tối hơn nền giấy: ảnh có nền sáng vẫn có
    thể được phát hiện nhờ màu sắc/kết cấu. Các vùng sát mép ảnh được giảm ưu tiên
    để tránh lấy nền bàn hoặc bóng đổ của trang báo.
    """
    h, w = gray.shape[:2]
    if h < 50 or w < 50:
        return []

    hsv = cv2.cvtColor(bgr_small, cv2.COLOR_BGR2HSV)
    saturation = hsv[:, :, 1]
    value = hsv[:, :, 2]

    # Loại các mảng tối phẳng nối với biên ảnh (thường là nền ngoài trang báo).
    dark_flat = (gray < 35).astype(np.uint8)
    _, labels = cv2.connectedComponents(dark_flat, connectivity=4)
    border_labels = set(np.unique(np.concatenate(
        [labels[0], labels[-1], labels[:, 0], labels[:, -1]]
    ))) - {0}
    exterior = np.isin(labels, list(border_labels)) if border_labels else np.zeros_like(gray, dtype=bool)
    exterior = cv2.dilate(exterior.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)

    valid_gray = gray[~exterior]
    if valid_gray.size < 1000:
        return []
    paper_val = float(np.percentile(valid_gray, 85))

    # Nhánh 1: vùng có độ tương phản rõ với nền giấy (ảnh màu hoặc ảnh đen trắng).
    dark_mask = gray < max(65.0, paper_val * 0.82)
    # Nhánh 2: vùng có màu sắc; hữu ích với ảnh sáng như sân đấu/áo đấu.
    color_mask = (saturation > 38) & (value > 35)
    # Nhánh 3: kết cấu cục bộ để hỗ trợ ảnh gần đơn sắc.
    local_mean = cv2.blur(gray, (21, 21))
    local_sq_mean = cv2.blur((gray.astype(np.float32) ** 2), (21, 21))
    local_std = np.sqrt(np.maximum(local_sq_mean - local_mean.astype(np.float32) ** 2, 0))
    texture_mask = (local_std > 17) & (gray < min(248.0, paper_val + 12))

    combined = ((dark_mask | color_mask | texture_mask) & ~exterior).astype(np.uint8) * 255
    # Xóa chữ/đường kẻ mảnh, sau đó nối các thành phần trong cùng một ảnh.
    k = max(9, (min(h, w) // 45) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
    combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel, iterations=2)
    open_k = max(3, (k // 3) | 1)
    combined = cv2.morphologyEx(
        combined, cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (open_k, open_k))
    )

    contours, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    page_area = float(w * h)
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        area = bw * bh
        if bw < w * 0.20 or bh < h * 0.07 or area < page_area * 0.025:
            continue
        if area > page_area * 0.55:
            continue
        roi_gray = gray[y:y + bh, x:x + bw]
        roi_sat = saturation[y:y + bh, x:x + bw]
        if roi_gray.size == 0:
            continue
        mean_sat = float(roi_sat.mean())
        std_gray = float(roi_gray.std())
        # Loại các khối nền/tiêu đề phẳng, nhưng giữ ảnh đơn sắc có kết cấu.
        if std_gray < 13 and mean_sat < 22:
            continue
        fill = float(cv2.contourArea(contour)) / float(max(1, area))
        # Ảnh trong báo thường có khung tương đối đặc; cho phép thấp hơn bản cũ
        # vì ảnh có thể bị chia bởi chữ/đường viền hoặc bị chụp nghiêng.
        if fill < 0.22:
            continue
        # Loại các dải ngang rất mỏng thường là banner/đường phân cách.
        aspect = bw / float(max(1, bh))
        if aspect > 5.5 or aspect < 0.28:
            continue
        score = (area / page_area) * (1.0 + min(mean_sat, 100) / 200.0) * (1.0 + min(std_gray, 80) / 160.0)
        candidates.append((score, (x, y, bw, bh)))

    # Sắp xếp theo điểm, đồng thời loại các khung lồng nhau gần như cùng một ảnh.
    candidates.sort(key=lambda item: item[0], reverse=True)
    boxes = []
    for _, box in candidates:
        x, y, bw, bh = box
        overlaps = False
        for bx, by, bbw, bbh in boxes:
            ix1, iy1 = max(x, bx), max(y, by)
            ix2, iy2 = min(x + bw, bx + bbw), min(y + bh, by + bbh)
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            smaller = min(bw * bh, bbw * bbh)
            if smaller and inter / smaller > 0.72:
                overlaps = True
                break
        if not overlaps:
            boxes.append(box)
    return boxes


def extract_article_images(img_bgr: np.ndarray, max_images: int = 4) -> list[np.ndarray]:
    """
    Trả về danh sách ảnh minh họa (BGR, độ phân giải gốc) cắt từ ảnh bài báo, lớn nhất trước.
    Không tìm thấy ảnh nào thì trả về danh sách rỗng.
    """
    if img_bgr is None or img_bgr.size == 0:
        return []

    h, w = img_bgr.shape[:2]
    scale = _WORK_WIDTH / float(w) if w > _WORK_WIDTH else 1.0
    small = cv2.resize(img_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale != 1.0 else img_bgr
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

    crops = []
    for x, y, bw, bh in _find_photo_boxes(gray, small)[:max_images]:
        x0, y0 = max(0, int(x / scale)), max(0, int(y / scale))
        x1, y1 = min(w, int((x + bw) / scale)), min(h, int((y + bh) / scale))
        crop = img_bgr[y0:y1, x0:x1]
        if crop.size:
            crops.append(crop)
    return crops


def encode_png(img_bgr: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img_bgr)
    return buf.tobytes() if ok else b""
