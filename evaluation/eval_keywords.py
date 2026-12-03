import os
import sys
import unicodedata
import pandas as pd

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules.keyword_tools import extract_keywords_yake, extract_keywords_keybert

WEIGHTS = {
    "goc_chup": 0.20,
    "nen_anh": 0.20,
    "phong_chu": 0.20,
    "nhieu": 0.20,
    "so_luong_chu": 0.20,
}

def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text)).replace("đ", "d").replace("Đ", "D").lower()
    nfkd = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in nfkd if not unicodedata.combining(c)).split())

def is_keyword_matched(human_kw: str, pred_kws: list[str]) -> bool:
    """Kiểm tra 1 từ khóa chuẩn có khớp hoặc trùng >= 50% số từ với từ khóa máy không."""
    h_norm = _norm(human_kw)
    h_words = set(h_norm.split())
    if not h_words:
        return False
    for p_kw in pred_kws:
        p_norm = _norm(p_kw)
        if h_norm in p_norm or p_norm in h_norm:
            return True
        p_words = set(p_norm.split())
        if len(h_words & p_words) / len(h_words) >= 0.5:
            return True
    return False

def keyword_recall(human_kws: list[str], pred_kws: list[str]) -> float:
    matched = sum(1 for h_kw in human_kws if is_keyword_matched(h_kw, pred_kws))
    return matched / len(human_kws) if human_kws else 0.0

def main():
    gt_df = pd.read_csv("data/ground_truth.csv")
    ocr_df = pd.read_csv("evaluation/results/ocr_detailed_results.csv")
    if "criterion" in ocr_df.columns:
        ocr_df = ocr_df.drop(columns=["criterion"])
    merged = pd.merge(gt_df, ocr_df, on="image_name")
    rows = []
    for _, row in merged.iterrows():
        text_input = unicodedata.normalize("NFC", str(row["easyocr_text"]))
        human_kws = [
            unicodedata.normalize("NFC", k.strip())
            for k in str(row["human_keywords"]).split(";") if k.strip()
        ]

        yake_kws = extract_keywords_yake(text_input, top_n=6)
        kb_kws = extract_keywords_keybert(text_input, top_n=6)

        yake_score = keyword_recall(human_kws, yake_kws)
        kb_score = keyword_recall(human_kws, kb_kws)

        rows.append({
            "image_name": row["image_name"],
            "criterion": row["criterion"],
            "weight": WEIGHTS.get(row["criterion"], 0.20),
            "human_keywords": "; ".join(human_kws),
            "yake_keywords": "; ".join(yake_kws),
            "keybert_keywords": "; ".join(kb_kws),
            "yake_score": round(yake_score, 4),
            "keybert_score": round(kb_score, 4),
        })
        print(f"Xong {row['image_name']} | YAKE: {yake_score:.2%} | KeyBERT: {kb_score:.2%}")

    res_df = pd.DataFrame(rows)
    os.makedirs("evaluation/results", exist_ok=True)
    res_df.to_csv("evaluation/results/keyword_detailed_results.csv", index=False, encoding="utf-8-sig")

    summary = res_df.groupby("criterion")[["yake_score", "keybert_score"]].mean()
    print("\n--- TRUNG BÌNH THEO TỪNG TIÊU CHÍ ---")
    print(summary)

    yake_final = sum(summary.loc[c, "yake_score"] * w for c, w in WEIGHTS.items() if c in summary.index)
    kb_final = sum(summary.loc[c, "keybert_score"] * w for c, w in WEIGHTS.items() if c in summary.index)

    print("\nĐIỂM TỔNG HỢP CÓ TRỌNG SỐ (TỪ KHÓA):")
    print(f"- YAKE!:   {yake_final:.4f} ({yake_final:.2%})")
    print(f"- KeyBERT: {kb_final:.4f} ({kb_final:.2%})")

if __name__ == "__main__":
    main()