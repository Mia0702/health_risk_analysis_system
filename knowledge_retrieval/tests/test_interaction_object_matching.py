"""迴歸測試：interaction_query 不可以引用「成分相符但藥物不符」的交互作用資料。

失敗案例：使用者問「魚油可以和抗凝血藥一起吃嗎」，目前 build_knowledge_query()
永遠無法從語意萃取的 entities.drugs／foods／supplements 取得任何查詢詞（這三個
欄位在目前的 Entities schema 裡根本不存在，永遠是空清單），導致 objects 永遠是
空的；而 LocalCsvAdapter.find_interactions() 在 objects 為空時，只用成分
（subjects）比對，回傳該成分所有交互作用紀錄，即使跟使用者實際問的藥物完全無關
（例如魚油 x 紅麴，兩者都是「抗凝血」相關的保健品，而不是使用者問的「抗凝血藥」
這個藥物類別）。

修正方式：build_knowledge_query() 除了讀取 entities.drugs/foods/supplements
（保留給未來語意萃取擴充後使用），也會從宣稱文字（claim_text／claimed_effect）
比對既有的 entity_aliases 詞彙表，抓出使用者實際提到的藥物／食物／保健品類別，
確保 objects 有機會被正確填入，讓 LocalCsvAdapter 既有的雙重比對邏輯真正生效。

這裡直接用真實的 health_triples_with_reasons.csv 資料（LocalCsvAdapter 會實際
載入），驗證整條「build_knowledge_query -> LocalCsvAdapter.find_interactions」
的真實比對結果，不使用假資料。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.query_builder import build_knowledge_query
from src.adapters.local_csv_adapter import LocalCsvAdapter


def _claim_pipeline_input(claim_text: str, subject: str) -> dict:
    """模擬 knowledge_bridge.normalize_semantic_input_for_knowledge() 產生的
    扁平格式（entities/label_information/claims 都在最上層）。
    """
    return {
        "entities": {
            "products": [subject],
            "ingredients": [],
            "drugs": [],
            "foods": [],
            "supplements": [],
            "diseases_or_conditions": [],
        },
        "label_information": {
            "ingredients": [],
            "active_or_key_ingredients": [subject],
        },
        "claims": [
            {
                "claim_text": claim_text,
                "subject": subject,
                "claimed_effect": claim_text,
                "claim_category": "general_promotion",
                "certainty_level": "unclear",
                "possible_red_flags": ["none"],
            }
        ],
    }


def test_build_knowledge_query_derives_drug_object_from_claim_text():
    """objects 應該能從宣稱文字比對出「抗凝血劑」，而不是永遠空清單。"""
    extracted = _claim_pipeline_input("魚油可以和抗凝血藥一起吃嗎", "魚油")
    query = build_knowledge_query(extracted)

    assert "魚油" in query["subjects"]
    assert "抗凝血劑" in query["objects"]


def test_fish_oil_anticoagulant_query_excludes_red_yeast_rice_evidence():
    """失敗案例的驗收：魚油＋抗凝血藥不得出現紅麴資料。"""
    extracted = _claim_pipeline_input("魚油可以和抗凝血藥一起吃嗎", "魚油")
    query = build_knowledge_query(extracted)

    adapter = LocalCsvAdapter()
    results = adapter.find_interactions(
        subjects=query["subjects"],
        objects=query["objects"],
        predicates=query["predicates"],
        max_results=20,
    )

    assert results, "魚油與抗凝血劑之間應該要有真實的交互作用證據可以命中"
    assert all(r["object"] != "紅麴" for r in results)
    assert all(r["subject"] == "魚油" for r in results)


def test_red_yeast_rice_lipid_lowering_drug_only_uses_red_yeast_rice_evidence():
    """驗收：紅麴＋降血脂藥只能使用紅麴相關證據。"""
    extracted = _claim_pipeline_input("紅麴可以和降血脂藥一起吃嗎", "紅麴")
    query = build_knowledge_query(extracted)

    assert "降血脂藥" in query["objects"]

    adapter = LocalCsvAdapter()
    results = adapter.find_interactions(
        subjects=query["subjects"],
        objects=query["objects"],
        predicates=query["predicates"],
        max_results=20,
    )

    assert results, "紅麴與降血脂藥之間應該要有真實的交互作用證據可以命中"
    assert all(r["subject"] == "紅麴" for r in results)


def test_matching_ingredient_but_mismatched_drug_does_not_hit():
    """驗收：成分符合但藥物不符時不得命中（魚油沒有降血脂藥的交互作用資料）。"""
    extracted = _claim_pipeline_input("魚油可以和降血脂藥一起吃嗎", "魚油")
    query = build_knowledge_query(extracted)

    assert "降血脂藥" in query["objects"]

    adapter = LocalCsvAdapter()
    results = adapter.find_interactions(
        subjects=query["subjects"],
        objects=query["objects"],
        predicates=query["predicates"],
        max_results=20,
    )

    assert results == []


def test_no_drug_mentioned_keeps_objects_empty():
    """使用者完全沒有提到藥物／食物／保健品類別時，objects 應維持空清單，
    不可以假裝有比對到任何藥物（規則 4 的前提條件）。
    """
    extracted = _claim_pipeline_input("魚油可以顧眼睛嗎", "魚油")
    query = build_knowledge_query(extracted)

    assert query["objects"] == []
