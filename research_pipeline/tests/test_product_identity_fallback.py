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


# ---------------------------------------------------------------------------
# Professor Release Round B.2.9 Task A：泛用成分／類別詞彙不得單獨當作
# 「特定產品身分」送進 Product Retrieval（見 product_retrieval_bridge.py
# 的 _is_specific_product_identity()／_GENERIC_INGREDIENT_OR_CATEGORY_TERMS）。
# ---------------------------------------------------------------------------


def test_bare_generic_ingredient_in_products_does_not_become_product_name():
    """真實案例重現：「我平常有在吃魚，還需要另外吃魚油嗎？」，語意萃取把
    「魚油」放進 entities.products（不是 entities.ingredients），且沒有
    label_information.product_name／brand_name、也沒有 entities.brands。
    這種情況下不得把「魚油」送進 Product Retrieval 當作 product_name，
    否則會查到多筆不相關的商業產品（例如「威望高濃度魚油」），誤判成
    使用者在問某個特定商品。
    """
    semantic_result = _semantic_result(
        entities={"products": ["魚油"], "brands": [], "ingredients": []},
        label_information={"product_name": None, "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name is None
    assert brand_name is None


def test_generic_ingredient_with_brand_still_becomes_product_query():
    """entities.products 是泛用成分詞彙，但有品牌陪同（例如「威望魚油」）
    時，代表使用者在問一個具體的品牌＋成分組合，不屬於本輪要攔截的裸泛用
    詞彙情境，必須維持既有行為，正常送進 Product Retrieval。
    """
    semantic_result = _semantic_result(
        entities={"products": ["魚油"], "brands": ["威望"], "ingredients": []},
        label_information={"product_name": None, "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name == "魚油"
    assert brand_name == "威望"


def test_specific_compound_product_name_is_unaffected_by_generic_guard():
    """CASE F 迴歸：「威望身寶寧」是具體的品牌＋產品複合名稱，不是清單裡的
    泛用成分／類別詞彙，即使沒有品牌陪同也必須維持既有 fallback 行為，不
    受本輪新增的泛用詞彙防護影響。
    """
    semantic_result = _semantic_result(
        entities={"products": ["威望身寶寧"], "brands": [], "ingredients": []},
        label_information={"product_name": None, "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name == "威望身寶寧"


def test_label_information_product_name_bypasses_generic_guard():
    """Priority 1（label_information.product_name）完全不受本輪新增的
    Priority 2 泛用詞彙防護影響——即使該值剛好是「魚油」這種泛用詞彙，
    只要是官方／OCR 已核對過的欄位，仍必須維持既有優先權，直接採用。
    """
    semantic_result = _semantic_result(
        entities={"products": ["某個完全不同的名稱"], "brands": []},
        label_information={"product_name": "魚油", "brand_name": None},
    )

    brand_name, product_name = extract_brand_and_product(semantic_result, None)

    assert product_name == "魚油"
