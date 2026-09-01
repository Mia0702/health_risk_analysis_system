"""RA-3 Section 2 — Interaction Context Pair Detection 真正修復。

真實 LINE log 確認的 P0 root cause：interaction_context_classifier.py 的
_classify_clause() 只有命中「嗎／可以…一起／能不能…」等疑問句型才會回
pair_query，導致「紅麴跟魚油」「魚油跟紅麴」這類沒有疑問語氣、但明確用
「跟」把兩個項目連在一起的說法被歸類成 mentioned_no_context，interaction
context 整個退回 product_only，即使資料庫其實查得到魚油×紅麴的已收錄
交互作用（reason_mechanism=也具有抗凝血效果／symptoms=可能增加出血
風險），也完全不會被計分。

本檔案直接使用 check_interactions()（真正的 production 查詢入口，跟
research_pipeline/knowledge_bridge 呼叫的是同一個函式）與真實的
LocalCsvAdapter／health_triples_with_reasons.csv 資料，不使用人工拼接的
"、".join(subjects) + "可以一起吃嗎"，而是四個「原樣」的真實 raw phrase。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.interaction_checker import check_interactions
from src.interaction_context_classifier import classify_interaction_context


def _extracted_information(raw_text: str, subjects: list[str]) -> dict:
    """模擬 research_pipeline/knowledge_bridge.normalize_semantic_input_for_
    knowledge() 產生的扁平格式——entities.ingredients 帶入語意萃取應該會
    辨識出的兩個具體標的（魚油／紅麴），raw_text 是「這句話原文」，不是
    人工拼接的問句。
    """
    return {
        "entities": {
            "products": [], "ingredients": subjects, "drugs": [], "foods": [],
            "supplements": [], "diseases_or_conditions": [],
        },
        "label_information": {"ingredients": [], "active_or_key_ingredients": []},
        "claims": [],
        "raw_text": raw_text,
    }


def test_a_raw_phrase_fish_oil_connector_red_yeast_rice_is_pair_query():
    result = check_interactions(_extracted_information("魚油跟紅麴", ["魚油", "紅麴"]))
    assert result["interaction_context_status"] == "pair_query"
    assert set(result["requested_pair_items"]) == {"魚油", "紅麴"}
    assert len(result["assessed_interactions"]) == 1
    top = result["assessed_interactions"][0]
    assert top["reason_mechanism"] == "也具有抗凝血效果"
    assert top["symptoms"] == "可能增加出血風險"
    assert top["severity"] == "high"


def test_b_raw_phrase_red_yeast_rice_connector_fish_oil_is_pair_query():
    result = check_interactions(_extracted_information("紅麴跟魚油", ["紅麴", "魚油"]))
    assert result["interaction_context_status"] == "pair_query"
    assert set(result["requested_pair_items"]) == {"魚油", "紅麴"}
    assert len(result["assessed_interactions"]) == 1
    top = result["assessed_interactions"][0]
    assert top["reason_mechanism"] == "也具有抗凝血效果"
    assert top["symptoms"] == "可能增加出血風險"
    assert top["severity"] == "high"


def test_c_raw_phrase_fish_oil_connector_red_yeast_rice_with_question_marker():
    result = check_interactions(
        _extracted_information("魚油跟紅麴可以一起吃嗎", ["魚油", "紅麴"])
    )
    assert result["interaction_context_status"] == "pair_query"
    assert set(result["requested_pair_items"]) == {"魚油", "紅麴"}
    assert len(result["assessed_interactions"]) == 1


def test_d_raw_phrase_red_yeast_rice_connector_fish_oil_with_question_marker():
    result = check_interactions(
        _extracted_information("紅麴跟魚油可以一起吃嗎", ["紅麴", "魚油"])
    )
    assert result["interaction_context_status"] == "pair_query"
    assert set(result["requested_pair_items"]) == {"魚油", "紅麴"}
    assert len(result["assessed_interactions"]) == 1


def test_abcd_reason_mechanism_symptoms_severity_are_consistent_across_orderings():
    results = [
        check_interactions(_extracted_information(text, subjects))
        for text, subjects in [
            ("魚油跟紅麴", ["魚油", "紅麴"]),
            ("紅麴跟魚油", ["紅麴", "魚油"]),
            ("魚油跟紅麴可以一起吃嗎", ["魚油", "紅麴"]),
            ("紅麴跟魚油可以一起吃嗎", ["紅麴", "魚油"]),
        ]
    ]
    tops = [r["assessed_interactions"][0] for r in results]
    reason_mechanisms = {t["reason_mechanism"] for t in tops}
    symptoms = {t["symptoms"] for t in tops}
    severities = {t["severity"] for t in tops}
    assert reason_mechanisms == {"也具有抗凝血效果"}
    assert symptoms == {"可能增加出血風險"}
    assert severities == {"high"}


# ---------------------------------------------------------------------------
# Negative controls — 不得因為本輪修正而誤判。
# ---------------------------------------------------------------------------


def test_negative_listing_sentence_is_not_pair_query():
    """「魚油、葉黃素都是保健食品」只是列舉敘述，用的是頓號「、」，不是
    「跟／和／與」這種明確搭配連接詞，不得被誤判成 pair_query。"""
    result = check_interactions(
        _extracted_information("魚油、葉黃素都是保健食品", ["魚油", "葉黃素"])
    )
    assert result["interaction_context_status"] != "pair_query"


def test_negative_negation_still_correctly_detected():
    """「我沒有吃紅麴，只吃魚油」的 negation 判斷不得因本輪修正而 regression。"""
    result = check_interactions(
        _extracted_information("我沒有吃紅麴，只吃魚油", ["紅麴", "魚油"])
    )
    assert "紅麴" in result["negated_user_items"]
    assert result["interaction_context_status"] != "confirmed_co_use"


def test_negative_confirmed_co_use_precedence_preserved():
    """明確表示「正在」同時使用兩項，仍必須是 confirmed_co_use，不得被
    pairing connector 規則覆蓋掉既有的 confirmed 判斷優先權。"""
    result = classify_interaction_context("我正在吃魚油跟紅麴", ["魚油", "紅麴"], ["魚油", "紅麴"])
    assert result["interaction_context_status"] == "confirmed_co_use"
    assert set(result["confirmed_user_items"]) == {"魚油", "紅麴"}


def test_negative_bare_connector_without_second_known_term_is_not_pair_query():
    """「跟」字純粹是介系詞、句子裡沒有第二個已知 interaction target 時，
    不得被誤判成 pair_query（例如「我跟朋友一起去買魚油」）。"""
    result = classify_interaction_context("我跟朋友一起去買魚油", [], ["魚油"])
    assert result["interaction_context_status"] != "pair_query"
