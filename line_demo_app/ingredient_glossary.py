"""受控中英文成分名稱對照表（顯示層專用）。

只用來把資料庫查到的原始英文原料名稱轉成長輩看得懂的中文說明，不影響檢索、
資料庫欄位或任何查詢邏輯。只收錄目前已知會出現在畫面上、且有把握標註角色與
說明的原料；查無對照時一律回傳「未知」，交由呼叫端標示「中文名稱待確認」，
不可以由 LLM 或其他方式自行猜測翻譯、分類或功效說明。

role_type：
- "active"：產品訴求的主要機能原料（例如魚油、DHA 藻油）。
- "nutrient"：明確的營養素（例如維生素 D3、維生素 E）。
- "other"：賦形劑、膠囊外殼、抗氧化劑等配方成分，不是產品訴求的主要成分。
- "unknown"：查無受控對照，不得猜測。
"""
from __future__ import annotations

import re

# key：正規化後（大寫、半形逗號、單一空白）的英文原料名稱
# value：(zh_name, role_type, plain_description)
# plain_description 只能填寫有把握、不涉及醫療功效宣稱的一般性說明；
# 沒有把握時寧可留空，不可自行延伸。
_INGREDIENT_GLOSSARY: dict[str, tuple[str, str, str]] = {
    "FISH OIL": ("魚油", "active", "萃取自魚類的油脂，是常見的 Omega-3 脂肪酸來源。"),
    "DHA ALGAL OIL": ("DHA 藻油", "active", "由藻類萃取，是 DHA（Omega-3 脂肪酸的一種）的來源。"),
    "EPA": ("EPA", "active", "Omega-3 脂肪酸的一種，常見於魚油產品中。"),
    "DHA": ("DHA", "active", "Omega-3 脂肪酸的一種，常見於魚油或藻油產品中。"),
    "TOCOPHEROLS CONCENTRATE, MIXED": (
        "混合濃縮生育醇（維生素E）",
        "other",
        "常添加於油脂類產品中作為抗氧化劑，幫助延緩油脂變質，非產品訴求的主要成分。",
    ),
    "CHOLECALCIFEROL (VITAMIN D3)": ("維生素D3", "nutrient", "脂溶性維生素，與鈣質吸收及骨骼健康有關。"),
    "CHOLECALCIFEROL": ("維生素D3", "nutrient", "脂溶性維生素，與鈣質吸收及骨骼健康有關。"),
    "DL-ALPHA-TOCOPHEROL (VITAMIN E)": ("維生素E", "nutrient", "脂溶性維生素，具抗氧化特性。"),
    "MEDIUM CHAIN TRIGLYCERIDES OIL": (
        "中鏈三酸甘油酯油",
        "other",
        "常見的油脂類基劑，用於調整膠囊內容物質地，非產品訴求的主要成分。",
    ),
    "CORNSTARCH": ("玉米澱粉", "other", "常見的膠囊或錠劑賦形劑，用於填充與成型，非產品訴求的主要成分。"),
    "CORN STARCH": ("玉米澱粉", "other", "常見的膠囊或錠劑賦形劑，用於填充與成型，非產品訴求的主要成分。"),
    "POTATO STARCH": ("馬鈴薯澱粉", "other", "常見的膠囊或錠劑賦形劑，用於填充與成型，非產品訴求的主要成分。"),
    "CARRAGEENAN": ("卡拉膠", "other", "常見的膠囊外殼成分，用於形成膠囊結構，非產品訴求的主要成分。"),
    "GLYCEROL": ("甘油", "other", "常見於軟膠囊外殼，用於增加柔軟度，非產品訴求的主要成分。"),
    "GELATIN": ("明膠", "other", "常見的軟膠囊外殼原料，非產品訴求的主要成分。"),
}


def _normalize_raw_name(value) -> str:
    """把資料庫原始英文名稱正規化，避免全形逗號、大小寫、多餘空白等差異造成比對不到。"""
    if not value:
        return ""
    text = str(value).strip().upper()
    text = text.replace("，", ",")
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def lookup_ingredient(raw_name: str) -> tuple[str | None, str, str]:
    """回傳 (zh_name, role_type, plain_description)。

    查無受控對照時回傳 (None, "unknown", "")，呼叫端必須顯示原文並標註
    「中文名稱待確認」，不可以自行猜測中文名稱、角色分類或功效說明。
    """
    entry = _INGREDIENT_GLOSSARY.get(_normalize_raw_name(raw_name))
    if not entry:
        return None, "unknown", ""
    zh_name, role_type, plain_description = entry
    return zh_name, role_type, plain_description
