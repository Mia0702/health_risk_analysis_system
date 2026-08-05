"""測試共用的 interaction context 判定函式（classify_interaction_context）。

核心原則：「查得到可能交互作用」不等於「使用者目前確實正在同時使用」。
這裡直接測試判定邏輯本身，不經過完整 pipeline，圖片／語音／文字三種輸入
共用同一份 raw_text 欄位與同一套規則，因此測試只需要涵蓋 raw_text 的內容
差異，不需要分別針對輸入類型各寫一套。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.interaction_context_classifier import classify_interaction_context


def test_product_only_when_no_object_mentioned():
    """只提供產品／成分，沒有提到任何藥物／食物／保健品類別時，判定為
    product_only，且不會有任何 confirmed／pair 項目。
    """
    result = classify_interaction_context("魚油有什麼注意事項", ["魚油"], [])
    assert result["interaction_context_status"] == "product_only"
    assert result["interaction_risk_scope"] == "informational"
    assert result["confirmed_user_items"] == []
    assert result["requested_pair_items"] == []


def test_pair_query_question_sentence():
    """明確詢問兩項東西能否搭配，但未表示目前正在同時使用，判定為 pair_query。"""
    result = classify_interaction_context("魚油和紅麴可以一起吃嗎", ["魚油"], ["紅麴"])
    assert result["interaction_context_status"] == "pair_query"
    assert result["interaction_risk_scope"] == "combination"
    assert result["requested_pair_items"] == ["紅麴"]
    assert result["confirmed_user_items"] == []


def test_pair_query_neng_bu_neng_phrasing():
    result = classify_interaction_context("魚油能不能跟抗凝血藥一起用", ["魚油"], ["抗凝血劑"])
    assert result["interaction_context_status"] == "pair_query"
    assert result["requested_pair_items"] == ["抗凝血劑"]


def test_confirmed_co_use_explicit_statement():
    """明確表示自己正在同時使用兩項以上項目時，判定為 confirmed_co_use。"""
    result = classify_interaction_context("我正在吃魚油和紅麴", ["魚油"], ["紅麴"])
    assert result["interaction_context_status"] == "confirmed_co_use"
    assert result["interaction_risk_scope"] == "personal"
    assert result["confirmed_user_items"] == ["紅麴"]


def test_confirmed_co_use_you_chi_phrasing():
    result = classify_interaction_context("我現在有吃魚油，也有吃抗凝血藥", ["魚油"], ["抗凝血劑"])
    assert result["interaction_context_status"] == "confirmed_co_use"
    assert result["confirmed_user_items"] == ["抗凝血劑"]


def test_uncertain_incomplete_speech_fragment():
    """語音辨識內容不完整（例如「我好像有吃紅……」）時，判定為 uncertain，
    不得先判定使用者正在同時使用。
    """
    result = classify_interaction_context("我好像有吃紅……", [], ["紅麴"])
    assert result["interaction_context_status"] == "uncertain"
    assert result["interaction_risk_scope"] == "clarification_required"
    assert result["confirmed_user_items"] == []


def test_negation_excludes_item_from_confirmed():
    """「我沒有吃紅麴，只吃魚油」：紅麴必須進入 negated_user_items，不得進入
    confirmed_user_items，且整體不得判定為 confirmed_co_use 或 pair_query。
    """
    result = classify_interaction_context("我沒有吃紅麴，只吃魚油", ["魚油"], ["紅麴"])
    assert result["negated_user_items"] == ["紅麴"]
    assert result["confirmed_user_items"] == []
    assert result["interaction_context_status"] == "product_only"


def test_hypothetical_statement_is_pair_query_not_confirmed():
    """「如果我吃紅麴呢」屬於假設語句，只能是 pair_query，不能被判為
    confirmed_co_use。
    """
    result = classify_interaction_context("如果我吃紅麴呢", [], ["紅麴"])
    assert result["interaction_context_status"] == "pair_query"
    assert result["requested_pair_items"] == ["紅麴"]


def test_mere_co_occurrence_without_verb_is_not_confirmed():
    """不得只因一句話同時出現兩個成分名稱，就自動認定使用者正在同時使用。"""
    result = classify_interaction_context("魚油紅麴", ["魚油"], ["紅麴"])
    assert result["interaction_context_status"] != "confirmed_co_use"
    assert result["confirmed_user_items"] == []


def test_empty_raw_text_with_objects_present_does_not_assume_confirmed():
    """完全沒有原始文字可比對語境時（例如舊資料／缺少 raw_text），即使
    objects 有值，也不得直接假設使用者正在同時使用。
    """
    result = classify_interaction_context("", ["魚油"], ["抗凝血劑"])
    assert result["interaction_context_status"] != "confirmed_co_use"
    assert result["confirmed_user_items"] == []
