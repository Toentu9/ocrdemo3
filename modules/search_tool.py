from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import re
import unicodedata
from urllib.parse import quote_plus, urlparse
import xml.etree.ElementTree as ET

import requests

try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None

# =============================================================================
# 1. CẤU HÌNH NGUỒN BÁO & HẰNG SỐ PHÂN LOẠI TỪ KHÓA
# =============================================================================
_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
}

_KNOWN_SOURCES = {
    "dantri.com.vn": "Báo Dân trí",
    "vnexpress.net": "VnExpress",
    "tuoitre.vn": "Tuổi Trẻ",
    "thanhnien.vn": "Thanh Niên",
    "vietnamnet.vn": "VietNamNet",
    "24h.com.vn": "24h",
    "thethao247.vn": "Thể Thao 247",
    "bongdaplus.vn": "Bóng Đá Plus",
    "vtcnews.vn": "VTC News",
    "vtv.vn": "VTV",
    "vov.vn": "VOV",
    "laodong.vn": "Lao Động",
    "nhandan.vn": "Nhân Dân",
    "tienphong.vn": "Tiền Phong",
    "nld.com.vn": "Người Lao Động",
    "sggp.org.vn": "Sài Gòn Giải Phóng",
    "qdnd.vn": "Quân Đội Nhân Dân",
    "baomoi.com": "Báo Mới",
    "baotintuc.vn": "Báo Tin Tức",
    "vietnamplus.vn": "VietnamPlus",
    "znews.vn": "Znews",
    "kenh14.vn": "Kenh14",
    "soha.vn": "Soha",
    "nguoiduatin.vn": "Người Đưa Tin",
    "webthethao.vn": "Webthethao",
}

_VN_SURNAMES = {
    "nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo",
    "dang", "bui", "do", "ho", "ngo", "duong", "ly", "trinh", "dinh", "dao",
    "doan", "truong", "cao", "mai", "luong", "ta", "thai", "chau", "ton",
    "quach", "la", "to", "tang", "ha", "chu", "mac", "vong", "danh", "thach",
}

_ANCHOR_HINTS = (
    "cup", "games", "league", "open", "olympic", "asiad", "asean", "sea",
    "world", "euro", "aff", "avc", "para", "championship", "giai", "vo dich",
    "chung ket", "ban ket", "tuyen", "doi tuyen", "bong da", "bong chuyen",
    "boi loi", "co vua", "cau long", "billiards", "pool", "dien kinh",
    "dai hoi", "toan quoc", "snooker", "carom",
)

# Từ khóa quá chung chung: khớp được không có nghĩa là bài liên quan
_GENERIC_KEYWORD_NORMS = {
    "vo dich", "thang", "thua", "chien thang", "that bai", "giai dau", "the thao", "doi tuyen",
    "hlv", "vdv", "viet nam", "tran dau", "bat ngo", "thanh tich", "huy chuong",
}

_KNOWN_SINGLE_LATIN = {
    "kazakhstan", "indonesia", "thailand", "malaysia", "singapore", "campuchia",
    "philippines", "myanmar", "laos", "vietnam", "japan", "korea", "china",
    "ronaldo", "messi", "arsenal", "liverpool", "chelsea", "barcelona",
    "olympic", "olympiad", "asiad", "premier", "league", "wimbledon", "roland",
}

_STOP_MATCH_TOKENS = {
    "va", "cua", "o", "tai", "trong", "cho", "voi", "la", "da", "se", "dang",
    "cac", "nhung", "mot", "the", "thao", "giai", "doi", "tuyen", "nam", "nu",
}

_QUERY_TYPO_FIXES = [
    (re.compile(r"\b([Vv])iệt\s+năm\b"), r"\1iệt Nam"),
    (re.compile(r"\b([Vv])iệt\s+Narn\b"), r"\1iệt Nam"),
    (re.compile(r"\bPara\s+Gam[ce]s?\b", re.IGNORECASE), "Para Games"),
    (re.compile(r"\b([Cc])ơ\s+vua\b"), r"\1ờ vua"),
    (re.compile(r"\b([Pp])hvc\b"), r"\1hục"),
]


# =============================================================================
# 2. CHUẨN HÓA VĂN BẢN, NHẬN DIỆN NGUỒN & SO KHỚP TỪ KHÓA THÔNG MINH
# =============================================================================
def _strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text)).replace("đ", "d").replace("Đ", "D").lower()
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _norm_tokens(text: str) -> list[str]:
    return [t for t in re.sub(r"[^\w\s]", " ", _strip_accents(text)).split() if t]


def _clean_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", html.unescape(str(text or "")))
    return re.sub(r"\s+", " ", clean).strip()


def _sanitize_keyword(kw: str) -> str:
    out = unicodedata.normalize("NFC", str(kw or "")).strip()
    for pat, rep in _QUERY_TYPO_FIXES:
        out = pat.sub(rep, out)
    return re.sub(r"\s+", " ", out).strip()


def _extract_source_name(url: str, fallback: str = "") -> str:
    if fallback and fallback.strip():
        return fallback.strip()
    try:
        host = urlparse(url).netloc.lower().removeprefix("www.")
        for domain, label in _KNOWN_SOURCES.items():
            if host == domain or host.endswith("." + domain):
                return label
        return host or "Báo điện tử"
    except Exception:
        return "Báo điện tử"


def _levenshtein_le1(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(c1 != c2 for c1, c2 in zip(a, b)) <= 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
        j += 1
    return True


def _is_person_entity(kw: str) -> bool:
    """Nhận diện từ khóa là tên VĐV/HLV (2–5 từ viết hoa hoặc có tiền tố chức danh)."""
    words = kw.split()
    if not (2 <= len(words) <= 5):
        return False
    norm = _strip_accents(kw)
    if norm.startswith(("hlv ", "vdv ", "kinh ngu ", "ky thu ", "co thu ")):
        return True
    if any(h in norm for h in _ANCHOR_HINTS) or any(ch.isdigit() for ch in kw):
        return False
    first = _strip_accents(words[0])
    cap_ratio = sum(1 for w in words if w and w[0].isupper()) / len(words)
    return (first in _VN_SURNAMES and cap_ratio >= 0.6) or cap_ratio == 1.0


def _quote_person(person: str) -> str:
    """Bỏ chức danh trước khi bọc ngoặc kép để 'HLV Tuấn Kiệt' vẫn khớp 'HLV Nguyễn Tuấn Kiệt'."""
    core = re.sub(r"^(?:HLV|VĐV|VDV|kình\s+ngư|kỳ\s+thủ|cơ\s+thủ|tay\s+vợt)\s+", "", person.strip(), flags=re.IGNORECASE)
    return f'"{core or person.strip()}"'


def _is_anchor_keyword(kw: str) -> bool:
    """Nhận diện từ khóa ngữ cảnh giải đấu, môn thể thao hoặc đội tuyển."""
    norm = _strip_accents(kw)
    return bool(re.search(r"\b(?:19|20)\d{2}\b", norm)) or any(h in norm for h in _ANCHOR_HINTS)


def _is_likely_ocr_outlier(kw: str) -> bool:
    """Nhận diện từ đơn không dấu bất thường (vd: 'Premior') để không làm hỏng truy vấn AND."""
    words = kw.split()
    if len(words) != 1:
        return False
    w = words[0]
    norm = _strip_accents(w)
    if len(w) <= 2 or w.isupper() or any(ch.isdigit() for ch in w) or norm != w.lower():
        return False
    return norm not in _KNOWN_SINGLE_LATIN


def _keyword_weight(kw: str) -> float:
    """Trọng số quan trọng của từ khóa khi xếp hạng: tên VĐV/HLV > giải đấu/môn > từ thường > từ chung chung/ngày tháng."""
    norm = " ".join(_norm_tokens(kw))
    if re.match(r"^(?:ngay|thang|nam)\b", norm) or re.fullmatch(r"[\d\s]+", norm or ""):
        return 0.3
    if norm in _GENERIC_KEYWORD_NORMS:
        return 0.5
    if _is_person_entity(kw):
        return 3.0
    if _is_anchor_keyword(kw):
        return 1.6
    return 1.0


def _keyword_matches_text(kw: str, norm_text: str, text_tokens: set[str]) -> bool:
    """Kiểm tra từ khóa khớp với tiêu đề + trích đoạn + URL (bỏ dấu & dung sai 1 ký tự OCR)."""
    norm_kw = _strip_accents(kw).strip()
    if not norm_kw:
        return False
    if norm_kw in norm_text:
        return True

    kw_tokens = _norm_tokens(kw)
    if not kw_tokens:
        return False

    if len(kw_tokens) == 1:
        tok = kw_tokens[0]
        if tok in text_tokens:
            return True
        if len(tok) >= 5 and not tok.isdigit():
            return any(abs(len(t) - len(tok)) <= 1 and t[0] == tok[0] and _levenshtein_le1(tok, t) for t in text_tokens)
        return False

    digits = [t for t in kw_tokens if t.isdigit()]
    if digits and not all(d in text_tokens for d in digits):
        return False

    sig_tokens = [t for t in kw_tokens if t not in _STOP_MATCH_TOKENS] or kw_tokens
    hits = 0
    for tk in sig_tokens:
        if tk in text_tokens:
            hits += 1
        elif len(tk) >= 4 and not tk.isdigit():
            if any(abs(len(t) - len(tk)) <= 1 and t[0] == tk[0] and _levenshtein_le1(tk, t) for t in text_tokens):
                hits += 1

    threshold = 0.75 if _is_person_entity(kw) else 0.65
    return (hits / len(sig_tokens)) >= threshold


# =============================================================================
# 3. LẬP KẾ HOẠCH TRUY VẤN ĐA TẦNG (CHỐNG NHIỄU 1 TỪ KHÓA LÀM CHẾT TÌM KIẾM)
# =============================================================================
def _build_search_plan(selected_kws: list[str], title_hint: str = "") -> list[dict]:
    """Tách bộ từ khóa thành 4–5 truy vấn gọn tập trung theo VĐV + Giải đấu/Môn."""
    clean_kws = [_sanitize_keyword(k) for k in selected_kws if str(k).strip()]
    reliable_kws = [k for k in clean_kws if not _is_likely_ocr_outlier(k)] or clean_kws

    persons = [k for k in reliable_kws if _is_person_entity(k)]
    anchors = [k for k in reliable_kws if _is_anchor_keyword(k) and k not in persons]
    details = [k for k in reliable_kws if k not in persons and k not in anchors]

    primary_anchor = anchors[0] if anchors else (reliable_kws[1] if len(reliable_kws) > 1 else "")
    secondary_anchor = anchors[1] if len(anchors) > 1 else ""

    plan, seen_queries = [], set()

    def _add(query: str, intent_kws: list[str], weight: float, exact_entity: bool = False):
        q = re.sub(r"\s+", " ", query).strip()
        q_key = _strip_accents(q)
        if not q or len(q_key) < 4 or q_key in seen_queries:
            return
        seen_queries.add(q_key)
        plan.append({
            "query": q,
            "intent_kws": [k for k in intent_kws if k],
            "weight": weight,
            "exact_entity": exact_entity,
        })

    # Tầng 1: Truy vấn theo từng VĐV chính + Giải đấu/Ngữ cảnh chính
    for idx, person in enumerate(persons[:2]):
        q_person = _quote_person(person)
        if primary_anchor:
            _add(f"{q_person} {primary_anchor}", [person, primary_anchor], 1.35 - idx * 0.1, exact_entity=True)
        elif secondary_anchor:
            _add(f"{q_person} {secondary_anchor}", [person, secondary_anchor], 1.25 - idx * 0.1, exact_entity=True)
        else:
            _add(f"{q_person} thể thao", [person], 1.15, exact_entity=True)

    # Tầng 2: Tổ hợp lõi 3 từ khóa sạch (đã loại từ đơn nhiễu OCR)
    core_combo = []
    for bucket in (persons[:1], anchors[:2], details[:1], reliable_kws):
        for kw in bucket:
            if kw not in core_combo and len(core_combo) < 3:
                core_combo.append(kw)
    if core_combo:
        _add(" ".join(core_combo), core_combo, 1.30)

    # Tầng 3: VĐV chính + Môn/Đội tuyển thứ 2 (vd: "Nguyễn Thị Mỹ Linh" tuyển cờ vua Việt Nam)
    if persons and secondary_anchor:
        _add(f"{_quote_person(persons[0])} {secondary_anchor}", [persons[0], secondary_anchor], 1.25, exact_entity=True)

    # Tầng 4: Tổ hợp giải đấu + môn/thành tích để bổ sung các bài tổng hợp cùng sự kiện
    if len(anchors) >= 2:
        _add(f"{anchors[0]} {anchors[1]}", anchors[:2], 1.05)
    elif anchors and details:
        _add(f"{anchors[0]} {details[0]}", [anchors[0], details[0]], 1.00)

    # Tầng 5: Tiêu đề nhận diện (nếu rõ ràng)
    clean_title = _sanitize_keyword(title_hint)
    if clean_title and 5 <= len(clean_title.split()) <= 18:
        _add(clean_title, reliable_kws[:3], 1.20)

    return plan[:5]


# =============================================================================
# 4. BỘ GỌI TÌM KIẾM SONG SONG (GOOGLE NEWS RSS + DUCKDUCKGO WEB)
# =============================================================================
def _search_google_news_rss(query: str, max_items: int = 8) -> list[dict]:
    """Truy vấn trực tiếp chỉ mục tin tức tiếng Việt của Google News RSS."""
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=vi&gl=VN&ceid=VN:vi"
    results = []
    try:
        resp = requests.get(url, headers=_HTTP_HEADERS, timeout=4.5)
        if resp.status_code != 200 or not resp.text:
            return []
        root = ET.fromstring(resp.content)
        for item in root.findall("./channel/item")[:max_items]:
            raw_title = _clean_html(item.findtext("title", ""))
            link = (item.findtext("link", "") or "").strip()
            desc = _clean_html(item.findtext("description", ""))
            source_el = item.find("source")
            source_name = source_el.text.strip() if source_el is not None and source_el.text else ""

            if source_name and raw_title.endswith(f" - {source_name}"):
                title = raw_title[: -(len(source_name) + 3)].strip()
            elif " - " in raw_title:
                title, fallback_src = raw_title.rsplit(" - ", 1)
                title, source_name = title.strip(), source_name or fallback_src.strip()
            else:
                title = raw_title

            if _strip_accents(desc).startswith(_strip_accents(title)[:40]) and len(desc) <= len(title) + 35:
                desc = ""

            if title and link:
                results.append({
                    "title": title,
                    "href": link,
                    "body": desc,
                    "source": _extract_source_name(link, fallback=source_name),
                })
    except Exception:
        return []
    return results


def _search_duckduckgo(query: str, max_items: int = 8) -> list[dict]:
    """Truy vấn toàn văn trang web qua DuckDuckGo để lấy trích đoạn nằm giữa bài báo."""
    if DDGS is None:
        return []
    results = []
    try:
        with DDGS(timeout=5) as ddgs:
            items = list(ddgs.text(query, region="vn-vi", max_results=max_items) or [])
        for it in items:
            title = _clean_html(it.get("title", ""))
            href = (it.get("href") or it.get("link") or "").strip()
            body = _clean_html(it.get("body") or it.get("snippet") or "")
            if title and href:
                results.append({
                    "title": title,
                    "href": href,
                    "body": body,
                    "source": _extract_source_name(href),
                })
    except Exception:
        return []
    return results


def _run_plan_task(task: dict, engine: str, per_query: int) -> tuple[dict, list[dict]]:
    if engine == "google_news":
        return task, _search_google_news_rss(task["query"], max_items=per_query)
    return task, _search_duckduckgo(task["query"], max_items=per_query)


# =============================================================================
# 5. HỢP NHẤT, KHỬ TRÙNG LẶP & XẾP HẠNG BÀI BÁO LIÊN QUAN
# =============================================================================
def _title_jaccard(a: str, b: str) -> float:
    wa, wb = set(_norm_tokens(a)), set(_norm_tokens(b))
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def _normalize_url_key(url: str) -> str:
    try:
        p = urlparse(url)
        return f"{p.netloc.lower().removeprefix('www.')}{p.path.rstrip('/').lower()}"
    except Exception:
        return url.strip().lower()


def search_related_articles(
    keywords: list[str],
    num_keywords: int = 5,
    max_results: int = 12,
    title_hint: str = "",
    direct_source: dict | None = None,
) -> tuple[list[str], list[dict]]:
    """
    Tìm kiếm đa tầng song song (Google News RSS + DuckDuckGo Web):
    - Tách nhiều truy vấn nhỏ theo thực thể VĐV + giải đấu để 1 từ nhiễu không làm chết tìm kiếm.
    - Hợp nhất kết quả, giữ trích đoạn đầy đủ nhất và xếp hạng ưu tiên bài khớp nhiều từ khóa nhất.
    """
    selected_kws = [_sanitize_keyword(k) for k in (keywords or [])[:num_keywords] if str(k).strip()]
    if not selected_kws and not title_hint:
        return [], []

    plan = _build_search_plan(selected_kws, title_hint=title_hint)
    per_query = max(6, min(10, max_results))

    jobs = []
    for idx, task in enumerate(plan):
        jobs.append((task, "google_news"))
        if idx < 3 and DDGS is not None:
            jobs.append((task, "duckduckgo"))

    raw_batches = []
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(jobs)))) as executor:
        futures = [executor.submit(_run_plan_task, task, eng, per_query) for task, eng in jobs]
        for fut in as_completed(futures):
            try:
                raw_batches.append(fut.result())
            except Exception:
                continue

    merged: list[dict] = []

    if isinstance(direct_source, dict) and direct_source.get("href"):
        merged.append({
            "title": _clean_html(direct_source.get("title") or title_hint or "Bài báo gốc từ ảnh"),
            "href": direct_source["href"],
            "body": _clean_html(direct_source.get("body", "")),
            "source": _extract_source_name(direct_source["href"], direct_source.get("source", "")),
            "url_key": _normalize_url_key(direct_source["href"]),
            "query_hits": set(selected_kws[:2]),
            "rrf_score": 2.0,
            "is_direct": True,
        })

    for task, items in raw_batches:
        verified_by_exact_query = set(task["intent_kws"]) if task.get("exact_entity") else set()
        for rank, item in enumerate(items, start=1):
            ukey = _normalize_url_key(item["href"])
            rrf_gain = task["weight"] / (20.0 + rank)

            existing = next(
                (m for m in merged if m["url_key"] == ukey or _title_jaccard(m["title"], item["title"]) >= 0.72),
                None,
            )
            if existing is None:
                merged.append({
                    "title": item["title"],
                    "href": item["href"],
                    "body": item["body"],
                    "source": item["source"],
                    "url_key": ukey,
                    "query_hits": set(verified_by_exact_query),
                    "rrf_score": rrf_gain,
                    "is_direct": False,
                })
            else:
                existing["rrf_score"] += rrf_gain
                existing["query_hits"].update(verified_by_exact_query)
                if "news.google.com" in existing["href"] and "news.google.com" not in item["href"]:
                    existing["href"], existing["url_key"], existing["source"] = item["href"], ukey, item["source"]
                if len(item["body"]) > len(existing["body"]):
                    existing["body"] = item["body"]

    total_kws = len(selected_kws)
    scored_results = []

    for m in merged:
        slug_text = re.sub(r"[-_/]+", " ", urlparse(m["href"]).path)
        combined = f"{m['title']} {m['body']} {slug_text}"
        norm_combined = _strip_accents(combined)
        combined_tokens = set(_norm_tokens(combined))

        matched_kws, text_match_count = [], 0
        for kw in selected_kws:
            if _keyword_matches_text(kw, norm_combined, combined_tokens):
                matched_kws.append(kw)
                text_match_count += 1

        # Chỉ tính từ khóa có bằng chứng xuất hiện trong tiêu đề, trích đoạn hoặc URL.
        # Việc một truy vấn chứa từ khóa không chứng minh bài báo thực sự nói về từ đó.
        if not matched_kws and not m["is_direct"]:
            continue

        weights = {k: _keyword_weight(k) for k in matched_kws}
        weighted_hits = sum(weights.values())
        title_hits = sum(
            1 for kw in matched_kws
            if _keyword_matches_text(kw, _strip_accents(m["title"]), set(_norm_tokens(m["title"])))
        )
        person_hit = any(_is_person_entity(k) for k in matched_kws)
        anchor_hit = any(_keyword_weight(k) == 1.6 for k in matched_kws)
        # Bài khớp ĐỒNG THỜI tên VĐV và giải đấu/môn là bài đúng sự kiện nhất
        synergy_bonus = 1.5 if (person_hit and anchor_hit) else 0.0
        direct_bonus = 10.0 if m["is_direct"] else 0.0
        # Ưu tiên từ khóa được xác nhận trong tiêu đề; RRF chỉ là tín hiệu phụ.
        title_bonus = min(title_hits, 4) * 0.8
        final_score = weighted_hits * 1.5 + title_bonus + synergy_bonus + m["rrf_score"] + direct_bonus

        scored_results.append({
            "title": m["title"],
            "href": m["href"],
            "body": m["body"],
            "source": m["source"],
            "matched_keywords": matched_kws,
            "match_count": len(matched_kws),
            "total_keywords": total_kws,
            "_score": final_score,
            "_has_person": person_hit,
        })

    # Xếp theo điểm trọng số (từ khóa quan trọng nặng hơn từ chung chung), không chỉ đếm số từ khóa khớp
    scored_results.sort(key=lambda x: x["_score"], reverse=True)

    # Ưu tiên giữ các bài khớp >= 2 từ khóa khi đã đủ số lượng, tránh bài lạc đề khớp 1 từ chung chung
    strong = [r for r in scored_results if r["match_count"] >= 2 or r["_has_person"]]
    final_list = (strong if len(strong) >= min(4, max_results) else scored_results)[:max_results]
    for r in final_list:
        r.pop("_score", None)
        r.pop("_has_person", None)

    return selected_kws, final_list
