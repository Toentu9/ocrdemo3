import re
import unicodedata

VN_UPPER = "A-ZĐÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
VN_LOWER = "a-zđàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
VN_LETTERS = VN_UPPER + VN_LOWER

# Từ mở đầu câu phổ biến (không ghép ngược sang trái thành tên riêng)
_COMMON_SENTENCE_STARTERS = {
    "ở", "tại", "trong", "ngoài", "trên", "dưới", "từ", "đến", "về", "với",
    "theo", "sau", "trước", "khi", "nếu", "vì", "do", "nhưng", "tuy", "dù",
    "còn", "và", "hoặc", "hay", "là", "có", "đã", "đang", "sẽ", "cũng",
    "vẫn", "chỉ", "rất", "quá", "sang", "qua", "bằng", "của", "cho", "để",
    "đây", "đó", "này", "kia", "anh", "chị", "cô", "ông", "bà", "họ",
    "chúng", "tôi", "một", "hai", "ba", "bốn", "năm", "các", "những",
    "điều", "việc", "ngày", "tháng", "trận", "giải", "đội", "môn", "nữ",
    "nam", "vận", "kình", "cầu", "tay", "cơ", "thủ", "phục", "thắng", "thua",
}

# Dòng header in ấn trình duyệt (vd: "11/22/26. 10-20 AM Vận động viên...")
_BROWSER_PRINT_HEADER_RE = re.compile(
    r"^\s*\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\s*[,.\-|]?\s*\d{1,2}[:.\-]\d{2}\s*(?:AM|PM|SA|CH)\b",
    re.IGNORECASE,
)
_TIME_ONLY_PRINT_HEADER_RE = re.compile(r"^\s*\d{1,2}[:.\-]\d{2}\s*(?:AM|PM|SA|CH)\b", re.IGNORECASE)
_OCR_TYPO_FIXES = [
    (re.compile(r"\b([Vv])iệt\s+năm\b"), r"\1iệt Nam"),
    (re.compile(r"\b([Vv])iệt\s+Narn\b"), r"\1iệt Nam"),
    (re.compile(r"\bPara\s+Gam[ce]s?\b", re.IGNORECASE), "Para Games"),
    (re.compile(r"\b([Vv])an\s+động\s+viên\b"), r"\1ận động viên"),
    (re.compile(r"\b([Tt])hể\s+thaq\b"), r"\1hể thao"),
    (re.compile(r"\b([Bb])óng\s+chuyên\b"), r"\1óng chuyền"),
    (re.compile(r"\b([Tt])hat\s+b[ạa]i\b"), r"\1hất bại"),
    (re.compile(r"\b([Nn])hiệu\b"), r"\1hiều"),
    (re.compile(r"\b([Aa])nh:\s*(AVC)\b"), r"Ảnh: \2"),
    (re.compile(r"\b([Cc])ơ\s+vua\b"), r"\1ờ vua"),
    (re.compile(r"\b([Pp])hvc\b"), r"\1hục"),
]
# Dòng chỉ chứa ngày giờ xuất bản
_STANDALONE_DATE_RE = re.compile(
    r"^\s*(?:(?:thứ\s+(?:hai|ba|tư|năm|sáu|bảy|[2-7])|chủ\s+nhật)\s*[,|\-–]?\s*)?"
    r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}(?:\s*[,|\-–]?\s*\d{1,2}[:.\-]\d{2}(?:\s*(?:AM|PM|SA|CH))?)?\s*$",
    re.IGNORECASE,
)


def _strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text)).replace("đ", "d").replace("Đ", "D").lower()
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _norm_tokens(text: str) -> list[str]:
    clean = re.sub(r"[^\w\s]", " ", _strip_accents(text))
    return [t for t in clean.split() if t]


def _levenshtein_le1(a: str, b: str) -> bool:
    """Kiểm tra nhanh hai chuỗi ngắn chỉ lệch tối đa 1 ký tự."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(c1 != c2 for c1, c2 in zip(a, b)) <= 1
    short, long_ = (a, b) if la < lb else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def _token_fuzzy_matches(tok_short: str, tok_long: str) -> bool:
    """
    Kiểm tra token ngắn có phải bản khớp, bản cắt cụt ở mép giấy, hoặc sai 1 ký tự OCR của token dài không.
    """
    if tok_short == tok_long:
        return True
    # Số liệu (năm, tỉ số, số huy chương) phải khớp tuyệt đối
    if tok_short.isdigit() or tok_long.isdigit():
        return False
    ls, ll = len(tok_short), len(tok_long)
    if ls < 2 or ll < 2:
        return False
    if tok_long.startswith(tok_short):
        return True
    # Tiền tố bị cắt cụt kèm lỗi OCR 1 ký tự ở chữ cuối (vd: 'gan' vs 'games')
    if ls >= 3 and ll >= ls:
        prefix = tok_long[:ls]
        if tok_short[0] == prefix[0] and _levenshtein_le1(tok_short, prefix):
            return True
    # Từ cùng cỡ sai 1 ký tự OCR (vd: 'thaq' vs 'thao', 'phvc' vs 'phuc')
    if ls >= 4 and ll >= 4 and tok_short[0] == tok_long[0] and _levenshtein_le1(tok_short, tok_long):
        return True
    return False


def _phrase_fuzzy_contained(short_phrase: str, long_phrase: str) -> bool:
    """Kiểm tra cụm ngắn có bị bao hàm (chính xác hoặc cắt cụt/mờ) trong cụm dài hơn không."""
    t_short = _norm_tokens(short_phrase)
    t_long = _norm_tokens(long_phrase)
    if not t_short or not t_long or len(t_short) > len(t_long):
        return False
    if len(t_short) == len(t_long) and t_short == t_long:
        return True

    matched = 0
    used_idx = set()
    for ts in t_short:
        for idx, tl in enumerate(t_long):
            if idx not in used_idx and _token_fuzzy_matches(ts, tl):
                used_idx.add(idx)
                matched += 1
                break
    return matched == len(t_short)


def _line_is_running_header_duplicate(cand_line: str, other_lines: list[str]) -> bool:
    """
    Phát hiện dòng tiêu đề in lặp/cắt cụt ở mép trang (cùng phần mở đầu và độ dài tương đương với dòng đầy đủ hơn).
    """
    t_cand = _norm_tokens(cand_line)
    if len(t_cand) < 4:
        return False
    for other in other_lines:
        t_other = _norm_tokens(other)
        if len(t_other) < len(t_cand) or len(t_other) > int(len(t_cand) * 1.6) + 2:
            continue
        if len(t_other) == len(t_cand) and len(other) <= len(cand_line):
            continue
        prefix_matches = sum(
            1 for a, b in zip(t_cand[:4], t_other[:4]) if _token_fuzzy_matches(a, b)
        )
        if prefix_matches < 3:
            continue
        hits = sum(1 for tc in t_cand if any(_token_fuzzy_matches(tc, to) for to in t_other))
        if hits / len(t_cand) >= 0.78:
            return True
    return False


def clean_ocr_raw_text(raw_text: str) -> tuple[str, list[str]]:
    """
    Làm sạch tổng quát văn bản OCR trước khi tách cấu trúc và rút từ khóa:
    - Chuyển dấu gạch dưới rác giữa các chữ thành khoảng trắng và sửa lỗi OCR hệ thống.
    - Loại bỏ dòng header in ấn trình duyệt (ngày giờ hoặc chỉ có giờ) và dòng ngày giờ rời.
    - Loại bỏ dòng running-header lặp/cắt cụt ở mép đầu hoặc cuối trang.
    """
    if not raw_text or not raw_text.strip():
        return "", []

    removed_noise = []
    lines = []
    for raw_ln in raw_text.splitlines():
        ln = unicodedata.normalize("NFC", raw_ln)
        ln = re.sub(rf"(?<=[{VN_LETTERS}0-9])_+(?=[{VN_LETTERS}0-9])", " ", ln)
        for pat, rep in _OCR_TYPO_FIXES:
            ln = pat.sub(rep, ln)
        ln = re.sub(r"\s+", " ", ln).strip()
        if ln:
            lines.append(ln)

    kept_stage1 = []
    for ln in lines:
        if (
            _BROWSER_PRINT_HEADER_RE.match(ln)
            or _TIME_ONLY_PRINT_HEADER_RE.match(ln)
            or _STANDALONE_DATE_RE.match(ln)
        ):
            removed_noise.append(ln)
            continue
        kept_stage1.append(ln)

    kept_stage2 = []
    n = len(kept_stage1)
    for idx, ln in enumerate(kept_stage1):
        is_edge = (idx < 3) or (idx >= n - 2)
        if is_edge and n >= 2:
            others = [kept_stage1[j] for j in range(n) if j != idx]
            if _line_is_running_header_duplicate(ln, others):
                removed_noise.append(ln)
                continue
        kept_stage2.append(ln)

    cleaned = "\n".join(kept_stage2).strip()
    if not cleaned:
        return "\n".join(lines), []
    return cleaned, removed_noise
def _is_capitalized_proper_token(tok: str) -> bool:
    core = re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", tok)
    if not core:
        return False
    return bool(re.match(rf"^[{VN_UPPER}]", core))


def _is_year_token(tok: str) -> bool:
    core = re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", tok)
    return bool(re.fullmatch(r"(?:19|20)\d{2}", core))


def expand_truncated_proper_noun(keyword: str, source_text: str) -> str:
    """
    Tự động khôi phục các tên riêng/thực thể bị cắt cụt do giới hạn n-gram:
    - Mở rộng sang phải tối đa 2 từ viết hoa liền kề (không có dấu câu ngắt) hoặc năm giải đấu.
    - Mở rộng sang trái tối đa 1 từ nếu từ khóa là tên riêng toàn viết hoa bị mất họ ở đầu.
    """
    kw = " ".join(str(keyword).split()).strip()
    if not kw or not source_text:
        return kw

    kw_words = kw.split()
    if not _is_capitalized_proper_token(kw_words[-1]):
        return kw

    raw_tokens = source_text.split()
    norm_source = [
        _strip_accents(re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", t))
        for t in raw_tokens
    ]
    norm_kw = [
        _strip_accents(re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", t))
        for t in kw_words
    ]
    klen = len(norm_kw)

    best_expansion = kw
    for i in range(len(norm_source) - klen + 1):
        if norm_source[i:i + klen] != norm_kw:
            continue

        matched_slice = raw_tokens[i:i + klen]
        if re.search(r"[,.;:!?)\]]$", matched_slice[-1]):
            continue

        # Mở rộng sang phải (vd: 'Trịnh Thị Bích' -> 'Trịnh Thị Bích Như', 'bóng chuyền nữ Việt' -> '... Việt Nam')
        right_extra = []
        j = i + klen
        while j < len(raw_tokens) and len(right_extra) < 2:
            nxt = raw_tokens[j]
            if re.match(r"^[(\[\"'“]", nxt):
                break
            nxt_core = re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", nxt)
            if _is_capitalized_proper_token(nxt_core) or _is_year_token(nxt_core):
                right_extra.append(nxt_core)
                if re.search(r"[,.;:!?)\]]$", nxt):
                    break
                j += 1
            else:
                break

        # Mở rộng sang trái tối đa 1 từ nếu toàn cụm đang là tên riêng viết hoa bị thiếu họ
        left_extra = []
        if all(_is_capitalized_proper_token(w) for w in kw_words) and i > 0:
            prev = raw_tokens[i - 1]
            if not re.search(r"[,.;:!?(\[\"'“]$", prev):
                prev_core = re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", prev)
                if _is_capitalized_proper_token(prev_core) and prev_core.lower() not in _COMMON_SENTENCE_STARTERS:
                    left_extra.append(prev_core)

        clean_mid = [re.sub(rf"^[^{VN_LETTERS}0-9]+|[^{VN_LETTERS}0-9]+$", "", t) for t in matched_slice]
        candidate = " ".join(left_extra + clean_mid + right_extra).strip()
        if len(candidate.split()) > len(best_expansion.split()):
            best_expansion = candidate

    return best_expansion


def refine_keywords(keywords: list[str], source_text: str) -> list[str]:
    """Mở rộng tên riêng bị cắt cụt và loại bỏ mọi từ khóa mảnh/cắt cụt bị bao hàm mờ bởi cụm đầy đủ hơn."""
    if not keywords:
        return []

    expanded = [expand_truncated_proper_noun(kw, source_text) for kw in keywords if str(kw).strip()]

    keep = []
    for idx, cand in enumerate(expanded):
        is_subsumed = False
        for jdx, other in enumerate(expanded):
            if idx == jdx:
                continue
            if len(_norm_tokens(other)) > len(_norm_tokens(cand)) and _phrase_fuzzy_contained(cand, other):
                is_subsumed = True
                break
        if is_subsumed:
            continue

        duplicate_found = False
        for k_i, existing in enumerate(keep):
            if _phrase_fuzzy_contained(cand, existing):
                duplicate_found = True
                break
            if _phrase_fuzzy_contained(existing, cand):
                if len(_norm_tokens(cand)) > len(_norm_tokens(existing)):
                    keep[k_i] = cand
                duplicate_found = True
                break
        if not duplicate_found:
            keep.append(cand)

    return keep


def refine_keyword_groups(kw_groups: dict, source_text: str) -> dict:
    """Áp dụng chuẩn hóa mở rộng tên riêng & khử mảnh cắt cụt cho toàn bộ nhóm từ khóa phân loại."""
    if not isinstance(kw_groups, dict):
        return {}
    out = {}
    for k, vals in kw_groups.items():
        out[k] = refine_keywords(vals, source_text) if isinstance(vals, list) else vals
    return out

# =============================================================================
# LỌC ĐỊA ĐIỂM / TÊN MÔN BỊ NHẬN NHẦM THÀNH TÊN NGƯỜI & BỔ SUNG GIẢI ĐẤU, NỘI DUNG THI ĐẤU
# =============================================================================
# Cụm chỉ địa điểm đứng ngay trước tên (vd: "Nhà thi đấu Nguyễn Du", "Sân vận động Mỹ Đình")
_VENUE_CUE_BEFORE_RE = re.compile(
    rf"(?:nhà\s+thi\s+đấu|nhà\s+thể\s+thao|nhà\s+văn\s+hóa|sân\s+vận\s+động|sân|cung\s+(?:thể\s+thao|thi\s+đấu|văn\s+hóa)|"
    rf"trung\s+tâm|trường|đường|phố|khách\s+sạn|công\s+viên|quận|huyện|phường)"
    rf"(?:\s+(?:thi\s+đấu|thể\s+thao|thể\s+dục\s+thể\s+thao|huấn\s+luyện|tập\s+luyện|vận\s+động))?\s*$",
    re.IGNORECASE,
)

# Từ chỉ tên môn/bộ môn: cụm chỉ gồm các từ này thì là môn thể thao chứ không phải tên người
_SPORT_ONLY_TOKENS = {
    "billiards", "billiard", "snooker", "pool", "carom", "bida", "tennis", "golf", "pickleball",
    "bong", "chuyen", "da", "ro", "ban", "vua", "boi", "loi", "dien", "kinh", "cau", "long",
}

_SURNAME_ONLY_TOKENS = {
    "nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang", "bui", "do",
    "ho", "ngo", "duong", "ly", "trinh", "dinh", "dao", "doan", "truong", "cao", "mai", "luong",
}

_PERSON_GROUP_KEYS = ("athletes", "coaches", "opponents")

# Giải đấu / nội dung thi đấu phổ biến mà bộ nhận diện gốc chưa phủ.
# Mẫu chạy trên chuỗi đã bỏ dấu + chữ thường (cùng độ dài với bản gốc) nên chịu được lỗi dấu và nhầm l/I/1 của OCR.
_EXTRA_TOURNAMENT_RES = [
    re.compile(
        r"\bdai\s+hoi\s+the\s+thao\s+(?:toan\s+quoc|sinh\s+vien|hoc\s+sinh)"
        r"(?:\s+[li1]an\s+thu\s+(?:[ivxlc]+|\d{1,2}))?"
    ),
    re.compile(r"\bhoi\s+khoe\s+phu\s+dong(?:\s+toan\s+quoc)?(?:\s+[li1]an\s+thu\s+(?:[ivxlc]+|\d{1,2}))?"),
]
_EXTRA_EVENT_RES = [
    re.compile(r"\bpool\s+\d{1,2}\s+bi(?:\s+(?:don|doi|dong\s+doi))?(?:\s+(?:nam|nu))?\b"),
    re.compile(r"\bcarom\s+\d\s+bang(?:\s+(?:don|doi|dong\s+doi))?(?:\s+(?:nam|nu))?\b"),
]


def _fold_same_len(text: str) -> str:
    """Bỏ dấu + chữ thường nhưng giữ NGUYÊN độ dài chuỗi (để cắt đúng đoạn từ văn bản gốc)."""
    out = []
    for ch in unicodedata.normalize("NFC", text):
        if ch in "đĐ":
            out.append("d")
            continue
        d = unicodedata.normalize("NFD", ch)
        out.append((d[0] if d else ch).lower())
    return "".join(out)


def is_venue_phrase(phrase: str, source_text: str) -> bool:
    """Bản công khai của _is_venue_phrase để app.py dùng lọc địa điểm."""
    return _is_venue_phrase(phrase, source_text)


def _is_venue_phrase(phrase: str, source_text: str) -> bool:
    """True nếu MỌI lần cụm này xuất hiện trong văn bản đều đứng ngay sau chức danh địa điểm."""
    phrase = " ".join(str(phrase or "").split())
    if not phrase or not source_text:
        return False
    text = unicodedata.normalize("NFC", source_text)
    occurrences = [m.start() for m in re.finditer(re.escape(phrase), text, flags=re.IGNORECASE)]
    if not occurrences:
        return False
    for pos in occurrences:
        before = text[max(0, pos - 40):pos]
        if not _VENUE_CUE_BEFORE_RE.search(before):
            return False
    return True


def _is_sport_name_only(phrase: str) -> bool:
    toks = _norm_tokens(phrase)
    return bool(toks) and all(t in _SPORT_ONLY_TOKENS for t in toks)


def drop_venue_keywords(keywords: list[str], source_text: str) -> list[str]:
    """Bỏ khỏi danh sách phẳng các từ khóa thực chất là địa điểm (vd: 'Nguyễn Du' sau 'Nhà thi đấu')."""
    return [k for k in (keywords or []) if not _is_venue_phrase(k, source_text)]


def sanitize_keyword_groups(kw_groups: dict, source_text: str) -> dict:
    """
    - Bỏ khỏi nhóm VĐV/HLV/Đối thủ: địa điểm ('Nhà thi đấu Nguyễn Du'), tên môn ('Billiards'), họ đứng một mình ('Nguyễn').
    - Bổ sung giải đấu (Đại hội Thể thao toàn quốc lần thứ X...) và nội dung thi đấu (pool 9 bi đơn nam...).
    """
    if not isinstance(kw_groups, dict):
        return {}
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in kw_groups.items()}
    text = unicodedata.normalize("NFC", source_text or "")

    for key in _PERSON_GROUP_KEYS:
        vals = out.get(key)
        if not isinstance(vals, list):
            continue
        kept = []
        for v in vals:
            toks = _norm_tokens(v)
            if _is_venue_phrase(v, text) or _is_sport_name_only(v):
                continue
            if len(toks) == 1 and toks[0] in _SURNAME_ONLY_TOKENS:
                continue
            kept.append(v)
        out[key] = kept

    folded = _fold_same_len(text)

    def _merge(key: str, patterns: list) -> None:
        existing = out.get(key) if isinstance(out.get(key), list) else []
        seen = {" ".join(_norm_tokens(x)) for x in existing}
        added = []
        for pat in patterns:
            for m in pat.finditer(folded):
                phrase = " ".join(text[m.start():m.end()].split()).strip(" ,.;:()")
                phrase = re.sub(r"\bIần\b", "lần", phrase)  # OCR hay đọc 'l' thành 'I'
                norm = " ".join(_norm_tokens(phrase))
                if phrase and norm not in seen:
                    seen.add(norm)
                    added.append(phrase)
        out[key] = sorted(added, key=len, reverse=True) + existing

    _merge("tournaments", _EXTRA_TOURNAMENT_RES)
    _merge("sports", _EXTRA_EVENT_RES)
    return out
