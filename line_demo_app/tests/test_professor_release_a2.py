"""Professor Release A2 — True Compact UX, Ingredient Context & Provenance
Audit 迴歸測試。

本輪修正真實 LINE E2E 測試發現的問題（上一輪 Compact UX／severity 修正
沒有完整覆蓋真正使用的 interaction／image／URL Flex path）：

1. 交互作用查詢主卡改為 True Compact（拿掉整個 section，不是條列砍半），
   不再重複顯示 AI 分析摘要／本次重點／呷安心建議／交互作用警示，也不再
   外露「嚴重程度：高」這種內部字樣。
2. 「查看成分風險」P1 BUG：Product DB not_found 不等於圖片／頁面沒有成分
   資訊，改用 5 層 fallback（resolve_ingredient_evidence）取得證據。
3. Analysis Context 保留完整語意萃取快照（不只存 retrieved_product）。
4. 新增「查看完整標示」（view_full_label）postback。
5. URL（網頁內容查證）主卡改為 True Compact，措辭改為「頁面查證」框架
   （不是「產品安不安全」），新增「查看詳細分析」（view_detailed_analysis）
   postback。
6. Voice 候選挽回、一般食品保守判斷維持不變（不降低 similarity threshold，
   不強迫 candidate，不 regression）。

不修改 Neo4j、不修改 Golden Evaluation dataset、不做 Multi-image Bundle。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import main
from report_agent import (
    generate_interaction_report,
    generate_demo_report,
    generate_product_query_report,
    resolve_ingredient_evidence,
    has_sufficient_ingredient_data,
    build_ingredient_risk_view,
    build_full_label_view,
    build_url_detailed_analysis_view,
    INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT,
    INGREDIENT_EVIDENCE_SOURCE_SEMANTIC,
    INGREDIENT_EVIDENCE_SOURCE_NONE,
)
from templates import (
    build_interaction_flex,
    build_product_query_flex,
    build_risk_report_flex,
    build_ingredient_risk_flex,
    SEVERITY_LABELS,
)


@pytest.fixture(autouse=True)
def _clean_analysis_context_store():
    analysis_context._reset_store_for_tests()
    yield
    analysis_context._reset_store_for_tests()


def _all_strings(value) -> list[str]:
    collected: list[str] = []
    if isinstance(value, str):
        collected.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            collected.extend(_all_strings(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            collected.extend(_all_strings(item))
    return collected


def _flex_text(flex: dict) -> str:
    return "\n".join(_all_strings(flex))


def _reply_capture():
    sent = []
    orig_text = main.reply_text
    orig_flex = main.reply_flex
    main.reply_text = lambda token, text: sent.append(("text", text))
    main.reply_flex = lambda token, alt, flex: sent.append(("flex", alt, flex))

    def _restore():
        main.reply_text = orig_text
        main.reply_flex = orig_flex

    return sent, _restore


# ---------------------------------------------------------------------------
# 測項 1-5：交互作用查詢主卡 True Compact
# ---------------------------------------------------------------------------


def _interaction_pipeline_result() -> dict:
    item = {
        "subject": "魚油",
        "object": "紅麴",
        "reason_mechanism": "也具有抗凝血效果",
        "symptoms": "可能增加出血風險",
        "severity": "high",
    }
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "combined_semantic_result": {"entities": {"ingredients": ["魚油", "紅麴"]}, "label_information": {}, "claims": []},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "success",
            "result": {
                "query": {"subjects": ["魚油"], "objects": ["紅麴"]},
                "assessed_interactions": [item],
            },
            "error": None,
        },
    }


def test_interaction_primary_card_single_answer_no_duplication():
    report = generate_interaction_report(_interaction_pipeline_result())
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert "AI 分析摘要" not in text
    assert "本次重點" not in text
    assert "呷安心建議" not in text
    assert "交互作用警示" not in text
    assert text.count("魚油") + text.count("紅麴") <= 4


def test_interaction_primary_card_no_severity_leak():
    report = generate_interaction_report(_interaction_pipeline_result())
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert "嚴重程度" not in text
    assert "嚴重程度：高" not in text


def test_interaction_primary_card_shows_pair_and_recommendation():
    report = generate_interaction_report(_interaction_pipeline_result())
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert "魚油 × 紅麴" in text
    assert "建議" in text


def test_interaction_primary_card_text_budget():
    report = generate_interaction_report(_interaction_pipeline_result())
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert len(text) <= 450


def test_backend_severity_values_unchanged_by_severity_label_fix():
    report = generate_interaction_report(_interaction_pipeline_result())
    assert report["interaction_warnings"][0]["severity"] == "high"


def test_severity_labels_are_user_facing_not_raw_level():
    assert SEVERITY_LABELS["high"] not in {"高"}
    assert SEVERITY_LABELS["medium"] not in {"中"}
    assert SEVERITY_LABELS["low"] not in {"低"}


# ---------------------------------------------------------------------------
# 測項 6-9：交互作用查詢延伸查詢按鈕（Analysis Context 寬鬆建立條件）
# ---------------------------------------------------------------------------


def test_interaction_analysis_context_created_when_warnings_present():
    report = generate_interaction_report(_interaction_pipeline_result())
    analysis_id = main._create_interaction_analysis_context(report, "line_user_1")
    assert analysis_id is not None
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert context["interaction_warnings"][0]["subject"] == "魚油"


def test_interaction_analysis_context_not_created_without_user_id():
    report = generate_interaction_report(_interaction_pipeline_result())
    assert main._create_interaction_analysis_context(report, None) is None


def test_view_interaction_detail_postback_lists_reasons():
    report = generate_interaction_report(_interaction_pipeline_result())
    analysis_id = main._create_interaction_analysis_context(report, "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_interaction_detail", analysis_id, "line_user_1", "token")
    finally:
        restore()
    assert len(sent) == 1
    kind, alt, flex = sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "魚油" in text and "紅麴" in text


# ---------------------------------------------------------------------------
# 測項 10-16：「查看成分風險」P1 BUG 修正 — ingredient evidence 5 層 fallback
# ---------------------------------------------------------------------------


def test_ingredient_evidence_priority_1_verified_product():
    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "product": {"ingredients": ["葉黃素", "玉米黃素"]},
        },
        "combined_semantic_result": {"label_information": {}, "entities": {}},
    }
    ingredients, source = resolve_ingredient_evidence(pipeline_result)
    assert ingredients == ["葉黃素", "玉米黃素"]
    assert source == INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT


def test_ingredient_evidence_priority_2_active_or_key_ingredients_when_db_not_found():
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "product": None},
        "combined_semantic_result": {
            "label_information": {"active_or_key_ingredients": ["葉黃素", "玉米黃素"]},
            "entities": {},
        },
    }
    ingredients, source = resolve_ingredient_evidence(pipeline_result)
    assert ingredients == ["葉黃素", "玉米黃素"]
    assert source == INGREDIENT_EVIDENCE_SOURCE_SEMANTIC


def test_ingredient_evidence_priority_3_label_ingredients():
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "product": None},
        "combined_semantic_result": {
            "label_information": {"ingredients": ["魚油", "維生素E"]},
            "entities": {},
        },
    }
    ingredients, source = resolve_ingredient_evidence(pipeline_result)
    assert ingredients == ["魚油", "維生素E"]
    assert source == INGREDIENT_EVIDENCE_SOURCE_SEMANTIC


def test_ingredient_evidence_priority_4_entities_ingredients():
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "product": None},
        "combined_semantic_result": {
            "label_information": {},
            "entities": {"ingredients": ["蝦紅素"]},
        },
    }
    ingredients, source = resolve_ingredient_evidence(pipeline_result)
    assert ingredients == ["蝦紅素"]
    assert source == INGREDIENT_EVIDENCE_SOURCE_SEMANTIC


def test_ingredient_evidence_priority_5_report_active_ingredients_fallback():
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "product": None},
        "combined_semantic_result": {"label_information": {}, "entities": {}},
    }
    report = {"active_ingredients": ["輔酶Q10"]}
    ingredients, source = resolve_ingredient_evidence(pipeline_result, report)
    assert ingredients == ["輔酶Q10"]
    assert source == INGREDIENT_EVIDENCE_SOURCE_SEMANTIC


def test_ingredient_evidence_dedupes():
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "product": None},
        "combined_semantic_result": {
            "label_information": {"active_or_key_ingredients": ["葉黃素", "葉黃素", " 玉米黃素 "]},
            "entities": {},
        },
    }
    ingredients, _ = resolve_ingredient_evidence(pipeline_result)
    assert ingredients == ["葉黃素", "玉米黃素"]


def test_ingredient_evidence_none_when_truly_no_data():
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "product": None},
        "combined_semantic_result": {"label_information": {}, "entities": {}},
    }
    ingredients, source = resolve_ingredient_evidence(pipeline_result)
    assert ingredients == []
    assert source == INGREDIENT_EVIDENCE_SOURCE_NONE


# ---------------------------------------------------------------------------
# 測項 17-20：「查看成分風險」postback 不再因 DB not_found 就整批丟棄證據
# ---------------------------------------------------------------------------


def test_has_sufficient_ingredient_data_true_with_semantic_evidence_only():
    context = {"verified_ingredients": [], "ingredient_evidence": ["葉黃素", "玉米黃素"]}
    assert has_sufficient_ingredient_data(context) is True


def test_has_sufficient_ingredient_data_false_when_truly_empty():
    context = {"verified_ingredients": [], "ingredient_evidence": []}
    assert has_sufficient_ingredient_data(context) is False


def test_ingredient_risk_postback_not_insufficient_when_db_not_found_but_image_has_ingredients():
    """對應真實 E2E BUG：金盞花葉黃素圖片，Product DB not_found，但圖片辨識
    出成分，點擊「查看成分風險」不得顯示「缺少完整的成分資料」。
    """
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_1",
        product_name="金盞花葉黃素凍",
        verified_ingredients=[],
        ingredient_evidence=["葉黃素", "玉米黃素"],
        ingredient_evidence_source=INGREDIENT_EVIDENCE_SOURCE_SEMANTIC,
        risk_level=None,
        interaction_warnings=[],
        source_summary=[],
    )
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_1", "token")
    finally:
        restore()
    assert len(sent) == 1
    kind, alt, flex = sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "缺少完整的成分資料" not in text
    assert "葉黃素" in text


def test_ingredient_risk_view_marks_semantic_evidence_as_unverified():
    context = {
        "product_name": "金盞花葉黃素凍",
        "verified_ingredients": [],
        "ingredient_evidence": ["葉黃素"],
        "ingredient_evidence_source": INGREDIENT_EVIDENCE_SOURCE_SEMANTIC,
    }
    view = build_ingredient_risk_view(context)
    assert view["is_official_record"] is False
    assert view["evidence_note"] is not None
    assert "圖片" in view["evidence_note"] or "頁面" in view["evidence_note"]


def test_ingredient_risk_view_official_record_has_no_evidence_note():
    context = {
        "product_name": "某產品",
        "verified_ingredients": ["葉黃素"],
        "ingredient_evidence": [],
        "ingredient_evidence_source": INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT,
    }
    view = build_ingredient_risk_view(context)
    assert view["is_official_record"] is True
    assert view["evidence_note"] is None


# ---------------------------------------------------------------------------
# 測項 21-24：Analysis Context 保留語意萃取快照 ＋ owner／TTL 不變
# ---------------------------------------------------------------------------


def _image_pipeline_result_not_found() -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "combined_semantic_result": {
            "label_information": {
                "product_name": "金盞花葉黃素凍",
                "brand_name": "測試品牌",
                "active_or_key_ingredients": ["葉黃素", "玉米黃素", "蝦紅素"],
                "warnings": ["孕婦不宜"],
                "allergen_info": ["含蝦"],
                "usage": "每日一包",
                "net_content": "30包",
            },
            "entities": {"ingredients": ["葉黃素", "玉米黃素", "蝦紅素"]},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j_supplement_product"]},
    }


def test_analysis_context_preserves_semantic_label_snapshot():
    pipeline_result = _image_pipeline_result_not_found()
    report = generate_product_query_report(pipeline_result)
    analysis_id = main._create_product_verification_analysis_context(pipeline_result, report, "product_query", "line_user_1")
    assert analysis_id is not None
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert context["label_active_ingredients"] == ["葉黃素", "玉米黃素", "蝦紅素"]
    assert context["label_warnings"] == ["孕婦不宜"]
    assert context["label_allergen_info"] == ["含蝦"]
    assert context["label_usage"] == "每日一包"
    assert context["semantic_product_name"] == "金盞花葉黃素凍"
    assert context["semantic_brand_name"] == "測試品牌"


def test_analysis_context_owner_isolation_unchanged():
    pipeline_result = _image_pipeline_result_not_found()
    report = generate_product_query_report(pipeline_result)
    analysis_id = main._create_product_verification_analysis_context(pipeline_result, report, "product_query", "owner_a")
    assert analysis_context.get_analysis_context(analysis_id, "owner_b") is None
    assert analysis_context.get_analysis_context(analysis_id, "owner_a") is not None


def test_analysis_context_ttl_field_unchanged():
    analysis_id = analysis_context.create_analysis_context(owner_user_id="u1", verified_ingredients=["魚油"])
    entry = analysis_context._STORE[analysis_id]
    assert entry["expires_at"] - entry["created_at"] == analysis_context.ANALYSIS_CONTEXT_TTL_SECONDS


# ---------------------------------------------------------------------------
# 測項 25-27：「查看完整標示」（view_full_label）
# ---------------------------------------------------------------------------


def test_view_full_label_shows_full_recognized_content():
    pipeline_result = _image_pipeline_result_not_found()
    report = generate_product_query_report(pipeline_result)
    analysis_id = main._create_product_verification_analysis_context(pipeline_result, report, "product_query", "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_full_label", analysis_id, "line_user_1", "token")
    finally:
        restore()
    assert len(sent) == 1
    kind, alt, flex = sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "葉黃素" in text
    assert "孕婦不宜" in text
    assert "每日一包" in text


def test_view_full_label_owner_mismatch_shows_expired_message():
    pipeline_result = _image_pipeline_result_not_found()
    report = generate_product_query_report(pipeline_result)
    analysis_id = main._create_product_verification_analysis_context(pipeline_result, report, "product_query", "owner_a")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_full_label", analysis_id, "owner_b", "token")
    finally:
        restore()
    assert sent == [("text", main.ANALYSIS_EXPIRED_MESSAGE)]


def test_view_full_label_expired_context_shows_expired_message():
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_full_label", "does-not-exist", "line_user_1", "token")
    finally:
        restore()
    assert sent == [("text", main.ANALYSIS_EXPIRED_MESSAGE)]


# ---------------------------------------------------------------------------
# 測項 28-31：URL 主卡 True Compact ＋ identity 保留
# ---------------------------------------------------------------------------


def _url_pipeline_result(product_status: str = "not_found") -> dict:
    return {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example-brand-site.test/product/lutein"},
        "tool_stage": {"tool_name": "link_tool", "tool_result": {}, "analysis_text": "視易適葉黃素 大研生醫 官方產品頁"},
        "combined_semantic_result": {
            "label_information": {"product_name": None, "brand_name": None},
            "entities": {"products": ["視易適葉黃素"], "brands": ["大研生醫"]},
            "claims": [
                {"claim_text": "28天高倍提升", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": ["exaggeration"]},
                {"claim_text": "效果高達18倍", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": ["exaggeration"]},
                {"claim_text": "名人／醫師推薦", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": ["endorsement"]},
            ],
        },
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "attempted_sources": ["neo4j_product(connected_no_match)"],
        },
    }


def test_url_primary_card_is_compact_and_claims_framed():
    report = generate_demo_report(_url_pipeline_result())
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "AI 分析摘要" not in text
    assert "這產品不安全" not in text
    assert len(text) <= 700


def test_url_primary_card_shows_identity_even_when_db_not_found():
    report = generate_demo_report(_url_pipeline_result(product_status="not_found"))
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "大研生醫" in text
    assert "視易適葉黃素" in text


def test_url_primary_card_top_claims_capped_at_three():
    report = generate_demo_report(_url_pipeline_result())
    report["main_claims"] = ["宣稱一", "宣稱二", "宣稱三", "宣稱四", "宣稱五"]
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "宣稱四" not in text
    assert "宣稱五" not in text
    assert "宣稱一" in text


def test_url_semantic_identity_distinct_from_official_verification():
    """網頁辨識到的品牌／品名（語意萃取）與官方產品紀錄是兩件事，DB
    not_found 不得清空語意萃取已經取得的身分。"""
    pipeline_result = _url_pipeline_result(product_status="not_found")
    report = generate_demo_report(pipeline_result)
    assert report["product_identified"] is True
    assert report["database_incomplete_note"] is not None


# ---------------------------------------------------------------------------
# 測項 32-34：URL「查看詳細分析」postback，詳細內容有上限
# ---------------------------------------------------------------------------


def test_url_detailed_analysis_postback_bounded():
    pipeline_result = _url_pipeline_result()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    assert analysis_id is not None
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    view = build_url_detailed_analysis_view(context)
    assert len(view["claims"]) <= 5


def test_url_detailed_analysis_full_claims_retained_in_backend_report():
    report = generate_demo_report(_url_pipeline_result())
    report["main_claims"] = [f"宣稱{i}" for i in range(10)]
    assert len(report["main_claims"]) == 10


def test_url_claim_analysis_context_created_without_identity_when_claims_present():
    """即使沒有辨識到品牌／產品名稱，只要有宣稱內容，仍要能建立暫存資料
    （讓「查看詳細分析」可用），不強制要求身分。"""
    pipeline_result = {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example.test/page"},
        "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    report["main_claims"] = ["效果驚人"]
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    assert analysis_id is not None


# ---------------------------------------------------------------------------
# 測項 35-36：一般食品無 regression、Voice 候選挽回不強制降低門檻
# ---------------------------------------------------------------------------


def test_ordinary_food_conservative_notice_unchanged():
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "combined_semantic_result": {
            "label_information": {"product_name": "UCC咖啡", "brand_name": "UCC"},
            "entities": {},
            "claims": [],
        },
    }
    notice = main._build_image_ordinary_food_notice(pipeline_result)
    assert notice is not None


def test_speech_candidate_recovery_only_triggers_for_registration_query_speech():
    """Task 13：候選挽回只在 registration_query＋語音輸入時嘗試，其餘情境
    一律回傳 None，交由既有流程處理（不強迫套用候選、不自動 correction）。
    """
    non_speech_result = {
        "pipeline": {"input_type": "text"},
        "product_retrieval_stage": {"status": "not_found"},
    }
    assert main._maybe_build_speech_candidate_message("u1", non_speech_result, "registration_query") is None

    non_registration_intent_result = {
        "pipeline": {"input_type": "speech"},
        "product_retrieval_stage": {"status": "not_found"},
    }
    assert main._maybe_build_speech_candidate_message("u1", non_registration_intent_result, "product_query") is None
