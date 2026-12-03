import os
import re
import tempfile
import unicodedata
import warnings

import streamlit as st

warnings.filterwarnings("ignore", message=".*pin_memory.*")

from modules.ocr_tools import auto_correct_image, get_easyocr_reader, ocr_best
from modules.image_extract import extract_article_images, encode_png
from modules.keyword_tools import (
    parse_article_structure,
    extract_keyword_groups,
    extract_keywords_yake,
)
from modules.text_postprocess import (
    clean_ocr_raw_text,
    refine_keywords,
    refine_keyword_groups,
    sanitize_keyword_groups,
    drop_venue_keywords,
    is_venue_phrase,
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

# Nhóm "times" (ngày tháng) không giúp tìm bài nên chỉ dùng làm phương án cuối cùng để đủ 5 từ khóa
PRIORITY_GROUP_ORDER = (
    "athletes",
    "coaches",
    "tournaments",
    "opponents",
    "sports",
    "scores",
    "results",
)

# Từ khóa quá chung chung (khớp với hàng nghìn bài) -> chỉ dùng khi không còn lựa chọn tốt hơn
GENERIC_KEYWORDS = {
    "vo dich", "thang", "thua", "chien thang", "that bai", "giai dau", "the thao", "doi tuyen",
    "hlv", "vdv", "viet nam", "tran dau", "bat ngo", "thanh tich", "huy chuong",
    "nhieu", "hang", "cu", "sau", "truoc", "o", "tai", "ngay",
}
_DATE_LIKE_RE = re.compile(r"^(?:ngay|thang|nam)\b|\d{1,2}\s*[/.\-]\s*\d{1,2}", re.IGNORECASE)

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


_DANGLING_EDGE_WORDS = {
    "lan", "thu", "cua", "va", "o", "tai", "trong", "voi", "cho", "la", "da", "cac", "nhung",
    "mot", "co", "duoc", "de", "khi", "sau", "truoc", "den", "tu", "ve", "nhu", "nay", "do",
}


def _is_fragment_kw(kw: str) -> bool:
    """
    Nhận diện cụm YAKE! bị cắt giữa câu (vd: 'thao toàn quốc lần', 'tiên nội dùng pool'):
    - bắt đầu/kết thúc bằng từ nối (lần, thứ, của, và, tại...), hoặc
    - từ 3 từ trở lên mà toàn chữ thường, không có chữ hoa/số nào (không phải tên riêng hay nội dung thi đấu).
    """
    words = str(kw or "").split()
    if not words:
        return True
    # OCR hay đọc 'l' thành 'I' ('Iần') nên sửa lại trước khi so với danh sách từ nối
    fixed = [re.sub(r"^I(?=[a-zà-ỹ])", "l", w) for w in words]
    if _norm_kw_key(fixed[0]) in _DANGLING_EDGE_WORDS or _norm_kw_key(fixed[-1]) in _DANGLING_EDGE_WORDS:
        return True
    # Từ ngắn bắt đầu bằng 'I' hoa mà phần sau là chữ thường ('Iần') là lỗi OCR chứ không phải tên riêng
    def _is_real_cap(w: str) -> bool:
        return w[0].isupper() and not re.fullmatch(r"I[a-zà-ỹ]{1,3}", w)
    if len(words) >= 3 and not any(_is_real_cap(w) or any(c.isdigit() for c in w) for w in words):
        return True
    return False


def _is_generic_kw(kw: str) -> bool:
    return _norm_kw_key(kw) in GENERIC_KEYWORDS


def _is_date_kw(kw: str) -> bool:
    return bool(_DATE_LIKE_RE.search(_norm_kw_key(kw)))



def _fallback_event_phrases(source_text: str) -> list[str]:
    """Lấy cụm mô tả quan hệ thi đấu có thật trong OCR (vd. đánh bại Kazakhstan)."""
    text = unicodedata.normalize("NFC", source_text or "")
    entity = r"[A-ZĐÀÁẢÃẠĂẰẮẲẴẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨƯỪỨỬỮỰỲÝỶỸỴ][\wÀ-ỹ]*(?:\s+[A-ZĐÀÁẢÃẠĂẰẮẲẴẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦƯỪỨỬỮỰỲÝỶỸỴ][\wÀ-ỹ]*){0,2}"
    patterns = (
        rf"(?i:\b(?:đánh\s+bại|hạ\s+gục|vượt\s+qua|phục\s+thù|thắng))\s+(?:đội\s+tuyển\s+)?({entity})",
        rf"(?i:\b(?:thất\s+bại\s+trước|thua\s+trước|đối\s+đầu\s+với))\s+(?:đội\s+tuyển\s+)?({entity})",
    )
    out = []
    seen = set()
    for pattern in patterns:
        for m in re.finditer(pattern, text):
            phrase = " ".join(m.group(0).split()).strip(" ,.;:()")
            # Bỏ phần tên bị OCR ghép từ ở cuối nếu đó là từ không phải chữ cái.
            phrase = re.sub(r"[^\wÀ-ỹ]+$", "", phrase)
            key = _norm_kw_key(phrase)
            if key and key not in seen:
                seen.add(key)
                out.append(phrase)
    return out


def _fallback_terms_from_text(source_text: str) -> list[str]:
    """Phương án cuối: cụm tên riêng viết hoa, rồi các từ dài xuất hiện nhiều nhất trong văn bản."""
    text = unicodedata.normalize("NFC", source_text or "")
    caps = []
    for phrase in re.findall(r"[A-ZĐ][\w]+(?:[ \t]+[A-ZĐ][\w]+){1,3}", text):
        words = phrase.split()
        # Cắt bỏ từ mở đầu câu kế tiếp bị dính vào ('Việt Nam Ngay' -> 'Việt Nam')
        while words and _norm_kw_key(words[-1]) in ("ngay", "thang", "nam") and len(words) > 1 and _norm_kw_key(words[-1]) != "nam":
            words.pop()
        if len(words) >= 2:
            caps.append(" ".join(words))
    words = [w for w in re.findall(r"[\w]{5,}", text.lower()) if not w.isdigit()]
    freq = sorted(set(words), key=lambda w: (-words.count(w), w))
    return caps + freq


def select_priority_keywords(
    keywords: list[str],
    kw_groups: dict,
    top_n: int = DEFAULT_NUM_KEYWORDS,
    source_text: str = "",
) -> list[str]:
    """
    Chọn đúng top_n (mặc định 5) từ khóa trọng tâm nhất, luôn cố gắng trả về ĐỦ top_n:
      - Vòng 1 (trụ cột nhận diện sự kiện): VĐV/HLV -> Giải đấu -> Đối thủ -> Môn/Nội dung thi đấu -> Tỉ số/Kết quả
      - Vòng 2 (lấp đầy theo ưu tiên nhóm thực thể)
      - Vòng 3: từ khóa sạch còn lại từ YAKE!
      - Vòng 4 (đảm bảo đủ số lượng): từ khóa chung chung, ngày tháng, rồi cụm tên riêng/từ nổi bật trong văn bản
    Từ khóa chung chung (vd: 'vô địch') và ngày tháng không được dùng ở vòng 1-3.
    """
    selected: list[str] = []

    def _try_add(
        item: str,
        allow_weak: bool = False,
        check_fragment: bool = False,
        allow_event_overlap: bool = False,
    ) -> bool:
        val = " ".join(str(item or "").split()).strip()
        if not val:
            return False
        if allow_event_overlap:
            val_norm = _norm_kw_key(val)
            if any(val_norm == _norm_kw_key(old) for old in selected):
                return False
        elif _is_duplicate_kw(val, selected):
            return False
        if not allow_weak and (_is_generic_kw(val) or _is_date_kw(val)):
            return False
        if check_fragment and _is_fragment_kw(val):
            return False
        if source_text and is_venue_phrase(val, source_text):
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
        _try_add(kw, check_fragment=True)

    # Vòng 3b: Giữ các cụm quan hệ thi đấu có thật trong câu, dù chúng chứa tên đối thủ
    # đã xuất hiện như một từ khóa độc lập (vd. "Kazakhstan" và "đánh bại Kazakhstan").
    if len(selected) < top_n:
        for phrase in _fallback_event_phrases(source_text):
            if len(selected) >= top_n:
                break
            _try_add(phrase, allow_event_overlap=True, check_fragment=True)

    # Tên viết tắt của liên đoàn/giải đấu (vd. AVC, AFC, FIFA) có thể hữu ích khi OCR
    # bắt được chú thích ảnh hoặc phần tên giải; bỏ các viết tắt chức danh/số liệu chung.
    if len(selected) < top_n:
        known_acronyms = {"AVC", "AFC", "FIFA", "FIBA", "ATP", "WTA", "NBA", "UEFA", "VTV", "VOV"}
        for acronym in re.findall(r"\b[A-ZĐ]{2,6}\b", unicodedata.normalize("NFC", source_text or "")):
            if acronym.upper() in known_acronyms and len(selected) < top_n:
                _try_add(acronym, allow_event_overlap=True)

    # Vòng 4: Đảm bảo đủ top_n - lấy tên riêng/từ nổi bật từ văn bản gốc, cuối cùng mới nới lỏng bộ lọc chung chung/ngày tháng
    if len(selected) < top_n:
        for term in _fallback_terms_from_text(source_text):
            if len(selected) >= top_n:
                break
            _try_add(term, check_fragment=True)
    if len(selected) < top_n:
        weak_pool = list(keywords or []) + [x for k in (*PRIORITY_GROUP_ORDER, "times") for x in _get(k)]
        for kw in weak_pool:
            if len(selected) >= top_n:
                break
            _try_add(kw, allow_weak=True, check_fragment=True)

    return selected[:top_n]


@st.cache_resource(show_spinner="Đang khởi tạo hệ thống lần đầu...")
def warmup_models() -> bool:
    """Nạp sẵn mô hình nhận dạng chữ 1 lần khi mở web."""
    get_easyocr_reader()
    return True


@st.cache_data(show_spinner=False)
def process_uploaded_image(img_bytes: bytes, pipeline_version: str = "v10") -> dict:
    """Xử lý trọn gói ảnh đầu vào: hiệu chỉnh ngầm -> OCR -> tách ảnh minh họa -> lọc nhiễu -> chọn 5 từ khóa ưu tiên."""
    with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
        tmp.write(img_bytes)
        tmp_path = tmp.name

    try:
        corrected_bgr, _, _ = auto_correct_image(tmp_path)
        raw_text = ocr_best(tmp_path, precorrected_bgr=corrected_bgr)
        if not raw_text.strip():
            return {"raw_text": "", "parsed": None, "keywords": [], "kw_groups": {}, "images": []}

        article_images = [encode_png(im) for im in extract_article_images(corrected_bgr)]

        cleaned_text, header_noise = clean_ocr_raw_text(raw_text)
        parsed = parse_article_structure(cleaned_text, fetch_url=False)
        parsed["noise_lines"] = header_noise + [
            nl for nl in (parsed.get("noise_lines") or []) if nl not in header_noise
        ]

        raw_keywords = extract_keywords_yake(cleaned_text, top_n=15, parsed=parsed)
        raw_groups = extract_keyword_groups(cleaned_text, parsed=parsed)

        ref_source = (parsed.get("clean_body") or cleaned_text).strip()
        refined_keywords = drop_venue_keywords(refine_keywords(raw_keywords, ref_source), cleaned_text)
        refined_groups = sanitize_keyword_groups(refine_keyword_groups(raw_groups, ref_source), cleaned_text)
        # Giữ lại một số chữ viết tắt của liên đoàn thể thao nếu chúng chỉ xuất hiện
        # trong chú thích ảnh (parse_article_structure có thể tách chú thích khỏi thân bài).
        useful_acronyms = re.findall(
            r"\b(?:AVC|AFC|FIFA|FIBA|ATP|WTA|NBA|UEFA|VTV|VOV)\b",
            cleaned_text, flags=re.IGNORECASE,
        )
        selection_source = ref_source
        if useful_acronyms:
            selection_source += "\n" + " ".join(dict.fromkeys(x.upper() for x in useful_acronyms))
        top_keywords = select_priority_keywords(
            refined_keywords, refined_groups, top_n=DEFAULT_NUM_KEYWORDS, source_text=selection_source
        )

        return {
            "raw_text": cleaned_text,
            "parsed": parsed,
            "keywords": top_keywords,
            "kw_groups": refined_groups,
            "images": article_images,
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


def _render_extracted_images(images: list) -> None:
    st.markdown("**Hình ảnh trích xuất từ bài báo:**")
    if not images:
        st.caption("Không phát hiện ảnh minh họa riêng trong bài báo này.")
        return
    cols = st.columns(min(len(images), 2))
    for idx, png in enumerate(images):
        with cols[idx % len(cols)]:
            st.image(png, width="stretch")
            st.download_button(
                f"Tải ảnh {idx + 1}", data=png, file_name=f"anh_trich_xuat_{idx + 1}.png",
                mime="image/png", key=f"dl_img_{idx}",
            )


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
            data = process_uploaded_image(uploaded_file.getvalue(), pipeline_version="v10")

        raw_text = data["raw_text"]
        st.subheader("2. Văn bản và hình ảnh trích xuất")

        if not raw_text.strip():
            st.error("Không nhận dạng được chữ nào trong ảnh. Vui lòng chọn ảnh có chữ rõ hơn.")
        else:
            parsed, keywords, kw_groups = data["parsed"], data["keywords"], data["kw_groups"]
            st.text_area("Nội dung bài báo đã làm sạch:", value=parsed["clean_body"] or raw_text, height=150)
            _render_metadata_expander(parsed)
            _render_extracted_images(data.get("images", []))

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

                st.subheader("4. Bài báo liên quan (Ưu tiên bài sát nội dung nhất)")
                _render_search_results(results)
                st.caption("Phiên bản pipeline: v8")
