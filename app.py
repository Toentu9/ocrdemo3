import os
import re
import tempfile
import unicodedata
import warnings

import streamlit as st

warnings.filterwarnings("ignore", message=".*pin_memory.*")

from modules.ocr_tools import auto_correct_image, get_easyocr_reader, ocr_easyocr
from modules.keyword_tools import (
    parse_article_structure,
    extract_keyword_groups,
    extract_keywords_yake,
)
from modules.text_postprocess import (
    clean_ocr_raw_text,
    refine_keywords,
    refine_keyword_groups,
)
from modules.search_tool import search_related_articles

# =============================================================================
# 1. CẤU HÌNH MẶC ĐỊNH & THỨ TỰ ƯU TIÊN TỪ KHÓA THỂ THAO
# =============================================================================
DEFAULT_NUM_KEYWORDS = 5
DEFAULT_MAX_RESULTS = 12

KEYWORD_GROUP_LABELS = [
    ("athletes", "Cầu thủ / VĐV"),
    ("coaches", "Huấn luyện viên"),
    ("opponents", "Đối thủ"),
    ("tournaments", "Giải đấu"),
    ("sports", "Môn thể thao / Đội tuyển"),
    ("results", "Kết quả / Thắng thua"),
    ("scores", "Tỉ số / Thành tích"),
    ("times", "Thời gian"),
]

PRIORITY_GROUP_ORDER = (
    "athletes",
    "coaches",
    "tournaments",
    "opponents",
    "sports",
    "scores",
    "results",
    "times",
)

st.set_page_config(page_title="Tìm kiếm Báo Thể Thao qua Hình ảnh", layout="wide")
st.title("Hệ thống Tìm kiếm Tin tức Thể thao dựa trên Hình ảnh")
st.caption("Đồ án 2 - Nhập môn Công nghệ Thông tin | Luồng xử lý: Hình ảnh -> Văn bản -> Từ khóa trọng tâm -> Tìm kiếm xếp hạng")


# =============================================================================
# 2. CHỌN LỌC 5 TỪ KHÓA ƯU TIÊN & XỬ LÝ ẢNH (CÓ CACHE)
# =============================================================================
def _norm_kw_key(text: str) -> str:
    s = unicodedata.normalize("NFC", str(text)).replace("đ", "d").replace("Đ", "D").lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def _is_duplicate_kw(cand: str, chosen: list[str]) -> bool:
    nc = _norm_kw_key(cand)
    if not nc:
        return True
    tc = set(nc.split())
    for ex in chosen:
        ne = _norm_kw_key(ex)
        if nc == ne or nc in ne or ne in nc:
            return True
        te = set(ne.split())
        if tc and te and (len(tc & te) / min(len(tc), len(te))) >= 0.75:
            return True
    return False


def select_priority_keywords(keywords: list[str], kw_groups: dict, top_n: int = DEFAULT_NUM_KEYWORDS) -> list[str]:
    """
    Chọn tối đa 5 từ khóa trọng tâm nhất theo đúng thứ tự ưu tiên báo thể thao:
      - Vòng 1 (Phủ đủ trụ cột nhận diện trận đấu): VĐV/HLV -> Giải đấu -> Đối thủ -> Môn/Đội tuyển -> Tỉ số/Kết quả
      - Vòng 2 (Lấp đầy theo ưu tiên): VĐV -> HLV -> Giải đấu -> Đối thủ -> Môn/Đội -> Tỉ số -> Kết quả -> Thời gian
      - Vòng 3 (Dự phòng): Các từ khóa sạch còn lại từ YAKE!
    """
    selected: list[str] = []

    def _try_add(item: str) -> bool:
        val = " ".join(str(item or "").split()).strip()
        if not val or _is_duplicate_kw(val, selected):
            return False
        selected.append(val)
        return True

    def _get(group_key: str) -> list[str]:
        vals = (kw_groups or {}).get(group_key, [])
        return vals if isinstance(vals, list) else []

    # Vòng 1: Lấy 1 đại diện mạnh nhất cho mỗi trụ cột chính
    if not any(_try_add(x) for x in _get("athletes")[:1]):
        for x in _get("coaches")[:1]:
            if _try_add(x):
                break

    for key in ("tournaments", "opponents", "sports"):
        for x in _get(key):
            if _try_add(x):
                break

    for key in ("scores", "results"):
        if any(_try_add(x) for x in _get(key)):
            break

    # Vòng 2: Lấp đầy theo thứ tự ưu tiên các nhóm thực thể thể thao
    for key in PRIORITY_GROUP_ORDER:
        for x in _get(key):
            if len(selected) >= top_n:
                return selected[:top_n]
            _try_add(x)

    # Vòng 3: Bổ sung từ danh sách từ khóa YAKE! nếu vẫn chưa đủ số lượng
    for kw in (keywords or []):
        if len(selected) >= top_n:
            break
        _try_add(kw)

    return selected[:top_n]


@st.cache_resource(show_spinner="Đang khởi tạo hệ thống lần đầu...")
def warmup_models() -> bool:
    """Nạp sẵn mô hình nhận dạng chữ 1 lần khi mở web."""
    get_easyocr_reader()
    return True


@st.cache_data(show_spinner=False)
def process_uploaded_image(img_bytes: bytes, pipeline_version: str = "v6") -> dict:
    """Xử lý trọn gói ảnh đầu vào: hiệu chỉnh ngầm -> OCR -> lọc nhiễu -> chọn 5 từ khóa ưu tiên."""
    with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
        tmp.write(img_bytes)
        tmp_path = tmp.name

    try:
        corrected_bgr, _, _ = auto_correct_image(tmp_path)
        raw_text = ocr_easyocr(tmp_path, precorrected_bgr=corrected_bgr)
        if not raw_text.strip():
            return {"raw_text": "", "parsed": None, "keywords": [], "kw_groups": {}}

        cleaned_text, header_noise = clean_ocr_raw_text(raw_text)
        parsed = parse_article_structure(cleaned_text, fetch_url=False)
        parsed["noise_lines"] = header_noise + [
            nl for nl in (parsed.get("noise_lines") or []) if nl not in header_noise
        ]

        raw_keywords = extract_keywords_yake(cleaned_text, top_n=10, parsed=parsed)
        raw_groups = extract_keyword_groups(cleaned_text, parsed=parsed)

        ref_source = (parsed.get("clean_body") or cleaned_text).strip()
        refined_keywords = refine_keywords(raw_keywords, ref_source)
        refined_groups = refine_keyword_groups(raw_groups, ref_source)
        top_keywords = select_priority_keywords(
            refined_keywords, refined_groups, top_n=DEFAULT_NUM_KEYWORDS
        )

        return {
            "raw_text": cleaned_text,
            "parsed": parsed,
            "keywords": top_keywords,
            "kw_groups": refined_groups,
        }
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@st.cache_data(show_spinner=False, ttl=600)
def cached_search(
    keywords_tuple: tuple[str, ...],
    title_hint: str,
    direct_source=None,
):
    """Lưu đệm kết quả tìm kiếm 12 bài báo trong 10 phút."""
    return search_related_articles(
        keywords=list(keywords_tuple),
        num_keywords=DEFAULT_NUM_KEYWORDS,
        max_results=DEFAULT_MAX_RESULTS,
        title_hint=title_hint,
        direct_source=direct_source,
    )


# =============================================================================
# 3. CÁC HÀM HIỂN THỊ GIAO DIỆN
# =============================================================================
def _render_metadata_expander(parsed: dict) -> None:
    if not (parsed["noise_lines"] or parsed["detected_urls"]):
        return
    with st.expander("Thông tin phụ / siêu dữ liệu đã tự động tách lọc"):
        if parsed["detected_urls"]:
            st.write("**Liên kết trích dẫn phát hiện trong ảnh:**")
            for url in parsed["detected_urls"]:
                st.code(url, language=None)
        if parsed["noise_lines"]:
            st.write("**Dòng nhiễu đã bỏ qua (ngày giờ in, tên báo, tác giả...):**")
            for nl in parsed["noise_lines"]:
                st.caption(f"• {nl}")


def _render_keyword_groups(kw_groups: dict) -> None:
    non_empty = [(label, kw_groups.get(key, [])) for key, label in KEYWORD_GROUP_LABELS if kw_groups.get(key)]
    if not non_empty:
        return
    with st.expander("Phân loại chi tiết các nhóm từ khóa trọng tâm"):
        for label, vals in non_empty:
            st.write(f"**{label}:** {', '.join(vals[:4])}")


def _render_search_results(results: list[dict]) -> None:
    if not results:
        st.warning("Chưa tìm thấy bài báo phù hợp cho hình ảnh này. Vui lòng thử lại với ảnh rõ chữ hơn.")
        return

    for idx, item in enumerate(results, start=1):
        matched = item["matched_keywords"]
        badge = f"Khớp {item['match_count']}/{item['total_keywords']} từ khóa"
        if matched:
            badge += f" ({', '.join(matched)})"

        st.markdown(f"**{idx}. [{item['title']}]({item['href']})**")
        st.caption(f"Nguồn: {item.get('source', 'Báo điện tử')}  |  {badge}")
        if item.get("body"):
            st.write(item["body"])


# =============================================================================
# 4. LUỒNG CHẠY CHÍNH CỦA ỨNG DỤNG WEB
# =============================================================================
warmup_models()

uploaded_file = st.file_uploader("Tải lên hình ảnh bài báo thể thao (.jpg, .png)", type=["jpg", "jpeg", "png"])

if uploaded_file is not None:
    col1, col2 = st.columns([1, 1.35])

    with col1:
        st.subheader("1. Hình ảnh đầu vào")
        st.image(uploaded_file, width="stretch")

    with col2:
        with st.spinner("Đang nhận dạng văn bản và phân tích bài báo..."):
            data = process_uploaded_image(uploaded_file.getvalue(), pipeline_version="v6")

        raw_text = data["raw_text"]
        st.subheader("2. Văn bản trích xuất")

        if not raw_text.strip():
            st.error("Không nhận dạng được chữ nào trong ảnh. Vui lòng chọn ảnh có chữ rõ hơn.")
        else:
            parsed, keywords, kw_groups = data["parsed"], data["keywords"], data["kw_groups"]
            st.text_area("Nội dung bài báo đã làm sạch:", value=parsed["clean_body"] or raw_text, height=150)
            _render_metadata_expander(parsed)

            st.subheader("3. Từ khóa trọng tâm")
            if not keywords:
                st.warning("Không trích xuất được từ khóa nào từ văn bản.")
            else:
                st.write(" • ".join(f"**`{kw}`**" for kw in keywords))
                _render_keyword_groups(kw_groups)

                with st.spinner("Đang truy xuất và xếp hạng các bài báo thể thao liên quan..."):
                    _, results = cached_search(
                        keywords_tuple=tuple(keywords),
                        title_hint=parsed["detected_title"],
                        direct_source=parsed["url_info"],
                    )

                st.subheader("4. Bài báo liên quan (Ưu tiên khớp nhiều từ khóa nhất)")
                _render_search_results(results)