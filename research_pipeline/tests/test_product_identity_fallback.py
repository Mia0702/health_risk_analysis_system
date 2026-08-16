"""P0 迴歸測試：product identity fallback（Neo4j Product Retrieval Phase 1，A 部分）。

真實案例：「威望身寶寧有健康食品許可嗎？」語意萃取有時會出現
entities.products=["威望身寶寧"] 但 label_information.product_name=None
（語意萃取本身的已知不穩定性），導致 Controller 最終拿到 product_name=None，
Product Retrieval 被 skipped。

一般性 fallback 規則：
  Priority 1：label_information.product_name
  Priority 2：entities.products 的第一筆
不得把 entities.ingredients 當成產品查詢目標，不 hardcode 特定產品名稱，
不修改語意萃取 prompt（純粹是這裡的後製欄位優先權邏輯）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.product_retrieval_bridge import extract_brand_and_product


def _semantic_result(entities: dict, label_information: dict) -> dict:
    return {
        "extracted_information": {
            "entities": entities,
            "label_information": label_information,
            "claims": [],
        }
    }


# ---------------------------------------------------------------------------
# 測項 1：entities.products fallback → product_name
# ---------------------------------------------------------------------------


def test_entities_products_fallback_when_label_information_missing():
    """真實案例重現：label_information.product_name 是 None，但
    entities.products 已經正確辨識出「威望身寶寧」。
    """
    semantic_result = _semantic_result(
        entities={"products": ["威望身寶寧"], "ingredients": [], "brands": []},
        label_information={"product_name": None, "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name == "威望身寶寧"
    assert brand_name is None


def test_fallback_also_works_via_combined_entities():
    """圖文合併（combined_semantic_result）情境下，fallback 邏輯同樣適用。"""
    combined = {
        "combined_entities": {"products": ["威望身寶寧"], "ingredients": []},
        "combined_label_information": [{"label_information": {"product_name": None, "brand_name": None}}],
    }

    brand_name, product_name = extract_brand_and_product({}, combined)

    assert product_name == "威望身寶寧"


# ---------------------------------------------------------------------------
# 測項 2：label_information.product_name 有值時仍優先
# ---------------------------------------------------------------------------


def test_label_information_product_name_still_takes_priority():
    """Priority 1 不得被 fallback 覆蓋：label_information.product_name 有值
    時，即使 entities.products 有不同的內容，仍必須以 label_information 為準。
    """
    semantic_result = _semantic_result(
        entities={"products": ["某個完全不同的產品名稱"], "ingredients": []},
        label_information={"product_name": "威望身寶寧", "brand_name": "維達股份有限公司"},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name == "威望身寶寧"
    assert brand_name == "維達股份有限公司"


# ---------------------------------------------------------------------------
# 額外規則：不得把 ingredient 當 product
# ---------------------------------------------------------------------------


def test_ingredients_are_never_used_as_product_fallback():
    """entities.products 是空的、只有 entities.ingredients 有資料時，不得誤
    把成分當成產品查詢目標——product_name 必須維持 None（Product Retrieval
    正確 skip，而不是拿成分名稱去誤查產品資料庫）。
    """
    semantic_result = _semantic_result(
        entities={"products": [], "ingredients": ["魚油", "DHA"]},
        label_information={"product_name": None, "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name is None


def test_no_entities_at_all_returns_none_not_crash():
    semantic_result = _semantic_result(entities={}, label_information={})

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert brand_name is None
    assert product_name is None


def test_empty_string_entries_in_products_are_skipped():
    """entities.products 第一筆是空字串時，必須找下一個非空項目，不得直接
    回傳空字串當作 product_name。
    """
    semantic_result = _semantic_result(
        entities={"products": ["", "  ", "威望身寶寧"], "ingredients": []},
        label_information={"product_name": None, "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name == "威望身寶寧"
