import os
import re
import sys
import pandas as pd
from collections import Counter

# Cho phép import từ thư mục modules ở cấp cha
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules.ocr_tools import ocr_tesseract, ocr_easyocr

WEIGHTS = {
    "goc_chup": 0.20,
    "nen_anh": 0.20,
    "phong_chu": 0.20,
    "nhieu": 0.20,
    "so_luong_chu": 0.20,
}

def tokenize(text: str):
    """Chuẩn hóa chữ thường và bỏ dấu câu để so sánh công bằng."""
    text = str(text).lower()
    text = re.sub(r'[^\w\s]', ' ', text)
    return text.split()

def word_match_accuracy(gt_text: str, pred_text: str) -> float:
    """Tính tỷ lệ từ nhận dạng đúng (có xét tần suất từ bằng Counter)."""
    gt_tokens = tokenize(gt_text)
    pred_tokens = tokenize(pred_text)
    if not gt_tokens:
        return 0.0
    gt_counts = Counter(gt_tokens)
    pred_counts = Counter(pred_tokens)
    matched = sum((gt_counts & pred_counts).values())
    return matched / len(gt_tokens)

def main():
    df = pd.read_csv("data/ground_truth.csv")
    rows = []

    for _, row in df.iterrows():
        img_path = os.path.join("data", "images", row["image_name"])
        gt_text = row["ground_truth_text"]

        tess_text = ocr_tesseract(img_path)
        easy_text = ocr_easyocr(img_path)

        tess_acc = word_match_accuracy(gt_text, tess_text)
        easy_acc = word_match_accuracy(gt_text, easy_text)

        rows.append({
            "image_name": row["image_name"],
            "criterion": row["criterion"],
            "tesseract_text": tess_text,
            "easyocr_text": easy_text,
            "tesseract_acc": round(tess_acc, 4),
            "easyocr_acc": round(easy_acc, 4),
        })
        print(f"Xong {row['image_name']} | Tesseract: {tess_acc:.2%} | EasyOCR: {easy_acc:.2%}")

    res_df = pd.DataFrame(rows)
    os.makedirs("evaluation/results", exist_ok=True)
    res_df.to_csv("evaluation/results/ocr_detailed_results.csv", index=False, encoding="utf-8-sig")

    # Tính trung bình theo từng tiêu chí và điểm tổng hợp có trọng số
    summary = res_df.groupby("criterion")[["tesseract_acc", "easyocr_acc"]].mean()
    print("\n--- TRUNG BÌNH THEO TỪNG TIÊU CHÍ ---")
    print(summary)

    tess_final = sum(summary.loc[c, "tesseract_acc"] * w for c, w in WEIGHTS.items() if c in summary.index)
    easy_final = sum(summary.loc[c, "easyocr_acc"] * w for c, w in WEIGHTS.items() if c in summary.index)

    print(f"\nĐIỂM TỔNG HỢP CÓ TRỌNG SỐ:")
    print(f"- Tesseract OCR: {tess_final:.4f} ({tess_final:.2%})")
    print(f"- EasyOCR:       {easy_final:.4f} ({easy_final:.2%})")

if __name__ == "__main__":
    main()