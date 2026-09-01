"""Product Verification Presentation Cleanup 迴歸測試。

本輪只修正 Product／Registration 查詢在真實 LINE E2E 中已確認的呈現與選卡
問題（不修改 Neo4j retrieval、不修改 backend scoring、不修改既有 Analysis
Context TTL／owner validation）：

Task A - 明確「許可／登記」查證問句優先判成 registration_query。
Task B - Registration Card 的「資料來源」必須使用真實 retrieval provenance，
         不得顯示 Neo4j／Supabase 這類系統儲存技術名稱。
Task C - Product（健康食品許可）與 SupplementProduct（錠狀／膠囊食品查驗
         登記）found 時的結論文案必須明確區分。
Task D - 「查看資料來源」postback 必須改用真實官方 provenance。
Task E - 純成分／交互作用問句（沒有指定品牌／產品）不得被要求補充品牌／
         產品名稱；只有 registration_query／product_query 真的無法辨識產品
         身分時才需要。

真實 Golden Case（已在正式 Neo4j 驗證過）：
- Case A：「威望身寶寧有健康食品許可嗎？」→ Neo4j Product found
  （record_type=health_food_permit，source_dataset_id=6951，source_info_id=19）。
- Case B：「愛智靈軟膠囊食品有登記嗎」→ Neo4j SupplementProduct found
  （record_type=tablet_capsule_registration，source_dataset_id=9047，
  source_info_id=23）。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import analysis_context
import main
from intent_classifier import classify_intent
from report_agent import (
    build_official_provenance_lines,
    generate_demo_report,
    generate_interaction_report,
    generate_registration_report,
)
from templates import build_registration_flex, build_risk_report_flex


import pytest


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


_HEALTH_FOOD_PRODUCT = {
    "record_type": "health_food_permit",
    "product_name": "威望身寶寧",
    "matched_product_name": "威望身寶寧",
    "brand_name": None,
    "applicant": "維達股份有限公司",
    "matched_applicant": "維達股份有限公司",
    "license_no": "衛署健食字第A00001號",
    "health_food_permit_number": "衛署健食字第A00001號",
    "ingredients": ["DHA", "魚油(EPA/DHA)"],
    "effects": ["調節血脂"],
    "certificate_status": "核可",
    "source_dataset_id": 6951,
    "source_info_id": 19,
    "source_type": "健康食品（官方核可）",
}

_SUPPLEMENT_PRODUCT = {
    "record_type": "tablet_capsule_registration",
    "product_name": "愛智靈軟膠囊食品",
    "matched_product_name": "愛智靈軟膠囊食品",
    "brand_name": None,
    "applicant": "達星貿易股份有限公司",
    "matched_applicant": "達星貿易股份有限公司",
    "license_no": "1086008390",
    "health_food_permit_number": None,
    "ingredients": ["DHA", "魚油(EPA/DHA)"],
    "issue_date": "2019-05-28",
    "expiry_date": "2029-05-28",
    "source_dataset_id": 9047,
    "source_info_id": 23,
    "source_type": "錠狀膠囊食品（進口／英文成分）",
}


def _registration_pipeline_result(product_retrieval_stage: dict) -> dict:
    return {
        "original_input": {"text": ""},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": product_retrieval_stage,
    }


# ---------------------------------------------------------------------------
# Task A（測項 1-3）：registration_query 優先判斷
# ---------------------------------------------------------------------------


def test_permit_question_classified_as_registration_query():
    assert classify_intent("威望身寶寧有健康食品許可嗎？") == "registration_query"


def test_registration_wording_question_classified_as_registration_query():
    assert classify_intent("愛智靈軟膠囊食品有登記嗎") == "registration_query"


def test_generic_health_food_question_is_not_registration_query():
    assert classify_intent("健康食品是什麼？") != "registration_query"
    assert classify_intent("健康食品有哪些？") != "registration_query"
    assert classify_intent("推薦健康食品") != "registration_query"


# ---------------------------------------------------------------------------
# Task C（測項 4-7）：Product／SupplementProduct 結論與欄位必須分開
# ---------------------------------------------------------------------------


def test_health_food_permit_conclusion_is_not_conflated_with_supplement_wording():
    pipeline_result = _registration_pipeline_result(
        {
            "status": "found",
            "source": "neo4j_product",
            "product": _HEALTH_FOOD_PRODUCT,
            "attempted_sources": ["neo4j_product"],
        }
    )
    pipeline_result["registration_tfda_verification_stage"] = {
        "status": "found",
        "tfda_product": _HEALTH_FOOD_PRODUCT,
        "tfda_verification_attempted": True,
        "tfda_verification_status": "found",
        "tfda_verification_mode": "official_cache",
    }
    report = generate_registration_report(pipeline_result)

    assert "健康食品許可" in report["conclusion_text"]
    assert "錠狀" not in report["conclusion_text"]
    assert "膠囊" not in report["conclusion_text"]


def test_tablet_capsule_registration_shows_distinct_conclusion_text():
    pipeline_result = _registration_pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_supplement_product"],
        }
    )
    report = generate_registration_report(pipeline_result)

    assert "錠狀／膠囊食品登記紀錄" in report["conclusion_text"]
    assert "不代表已核准保健功效" in report["conclusion_text"]


def test_tablet_capsule_registration_not_shown_as_health_food_permit():
    pipeline_result = _registration_pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_supplement_product"],
        }
    )
    report = generate_registration_report(pipeline_result)

    assert report["registration_verification_status"] != "official_confirmed"
    assert report["verification_available"] is False

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "已核准保健功效" not in flex_text.replace("不代表已核准保健功效", "")
    assert "健康食品認證" not in flex_text


def test_applicant_is_not_displayed_as_brand():
    pipeline_result = _registration_pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_supplement_product"],
        }
    )
    report = generate_registration_report(pipeline_result)
    assert report["matched_applicant"] == "達星貿易股份有限公司"

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "申請商：達星貿易股份有限公司" in flex_text
    assert "品牌：達星貿易股份有限公司" not in flex_text


# ---------------------------------------------------------------------------
# Task B（測項 8-10）：資料來源必須使用真實 provenance，不得顯示 Neo4j／
# Supabase「未執行查詢」這類矛盾字樣
# ---------------------------------------------------------------------------


# Release Acceptance Fix RA-1 Section 22：Source UI Cleanup——
# official_dataset／資料集編號／InfoId 是內部技術欄位，不得直接組進
# user-facing 的來源說明文字（backend／product dict 本身仍完整保留這些
# 欄位，只是不外露），改用 record_type 判斷官方資料類型的通用文字。


def test_dataset_6951_shows_official_health_food_provenance():
    lines = build_official_provenance_lines(_HEALTH_FOOD_PRODUCT)
    assert lines is not None
    joined = "\n".join(lines)
    assert "衛生福利部食品藥物管理署（TFDA）" in joined
    assert "健康食品許可資料" in joined
    assert "資料集編號" not in joined
    assert "InfoId" not in joined
    assert "Neo4j" not in joined
    assert "Supabase" not in joined


def test_dataset_9047_shows_official_tablet_capsule_provenance():
    lines = build_official_provenance_lines(_SUPPLEMENT_PRODUCT)
    assert lines is not None
    joined = "\n".join(lines)
    assert "衛生福利部食品藥物管理署（TFDA）" in joined
    assert "錠狀／膠囊食品查驗登記資料" in joined
    assert "資料集編號" not in joined
    assert "InfoId" not in joined
    assert "Neo4j" not in joined
    assert "Supabase" not in joined


def test_successful_neo4j_find_does_not_show_not_queried_wording():
    pipeline_result = _registration_pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_product(connected_no_match)", "neo4j_supplement_product"],
        }
    )
    report = generate_registration_report(pipeline_result)
    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)

    assert "Neo4j：未執行查詢" not in flex_text
    assert "Supabase：未執行查詢" not in flex_text
    assert "Neo4j" not in flex_text
    assert "Supabase" not in flex_text
    assert "資料集編號" not in flex_text
    assert "錠狀／膠囊食品查驗登記資料" in flex_text


# ---------------------------------------------------------------------------
# Task D（測項 11-12）：「查看資料來源」postback 改用真實官方來源
# ---------------------------------------------------------------------------


def test_view_sources_postback_shows_real_provenance():
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_1",
        source_summary=build_official_provenance_lines(_HEALTH_FOOD_PRODUCT),
    )

    sent = []
    orig_reply_text = main.reply_text
    orig_reply_flex = main.reply_flex
    main.reply_text = lambda token, text: sent.append(("text", text))
    main.reply_flex = lambda token, alt, flex: sent.append(("flex", alt, flex))
    try:
        main._handle_analysis_extension_postback("view_sources", analysis_id, "line_user_1", "reply-token-1")
    finally:
        main.reply_text = orig_reply_text
        main.reply_flex = orig_reply_flex

    assert len(sent) == 1
    kind, text = sent[0]
    assert kind == "text"
    assert "健康食品許可資料" in text
    assert "資料集編號" not in text
    assert "Neo4j" not in text
    assert "Supabase" not in text
    assert "產品資料庫" not in text


def test_view_sources_postback_without_provenance_shows_honest_fallback():
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_1",
        source_summary=[],
    )

    sent = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, text: sent.append(("text", text))
    try:
        main._handle_analysis_extension_postback("view_sources", analysis_id, "line_user_1", "reply-token-1")
    finally:
        main.reply_text = orig_reply_text

    assert sent == [("text", "本次尚未取得可驗證的產品資料來源。")]


# ---------------------------------------------------------------------------
# Task E（測項 13-14）：資訊不足文案必須依情境區分
# ---------------------------------------------------------------------------


def _pure_interaction_pipeline_result(raw_text: str) -> dict:
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["魚油", "紅麴"]},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": [],
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "disabled",
            "result": {},
            "error": None,
        },
    }


def test_pure_ingredient_question_without_product_does_not_require_brand():
    pipeline_result = _pure_interaction_pipeline_result("魚油和紅麴可以一起吃嗎？")
    report = generate_demo_report(pipeline_result)

    assert report["no_product_message"] == "本次未提供特定產品資料，因此僅針對您詢問的成分或搭配資訊進行分析。"
    assert "請補充完整的品牌與產品名稱" not in report["no_product_message"]

    flex = build_risk_report_flex(report)
    flex_text = _flex_text(flex)
    assert "請補充完整的品牌與產品名稱" not in flex_text
    assert "請提供更清楚產品照片" not in flex_text


def test_registration_query_with_missing_product_identity_still_requires_supplement():
    pipeline_result = _registration_pipeline_result(
        {"status": "skipped", "source": None, "product": None, "attempted_sources": []}
    )
    report = generate_registration_report(pipeline_result)

    assert report["next_step_note"] == "請提供完整的品牌與產品名稱，或更清楚的照片，以便查詢官方登記資料。"


# ---------------------------------------------------------------------------
# 測項 15-18：既有功能不得 regression（本輪未修改 backend scoring／Neo4j
# retrieval／Analysis Context TTL／owner validation，這裡只做輕量煙霧測試）
# ---------------------------------------------------------------------------


def test_ingredient_risk_postback_still_works_after_this_round_changes():
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_1",
        verified_ingredients=["魚油"],
        risk_level="medium",
        interaction_warnings=[],
    )

    sent = []
    orig_reply_flex = main.reply_flex
    main.reply_flex = lambda token, alt, flex: sent.append(("flex", alt, flex))
    try:
        main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_1", "reply-token-1")
    finally:
        main.reply_flex = orig_reply_flex

    assert len(sent) == 1
    assert sent[0][0] == "flex"
    assert sent[0][1] == "成分風險摘要"


def test_scam_signal_detection_not_regressed():
    pipeline_result = _pure_interaction_pipeline_result("這個私訊購買的保健食品是真的嗎？可以相信嗎？")
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True


def test_interaction_report_generation_not_regressed():
    item = {
        "subject": "魚油",
        "predicate": "Contraindication_Supplement",
        "object": "紅麴",
        "interaction_category": "supplement",
        "reason_mechanism": "也具有抗凝血效果",
        "symptoms": "可能增加出血風險",
        "match_type": "exact",
        "source": "local_health_interaction_csv",
        "severity": "high",
    }
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial",
            "result": {
                "query": {"subjects": ["魚油", "紅麴"], "objects": [], "raw_text": "魚油和紅麴可以一起吃嗎？"},
                "interaction_results": [item],
                "potential_interactions": [item],
                "assessed_interactions": [item],
                "confirmed_interactions": [],
                "interaction_context_status": "pair_query",
                "interaction_risk_scope": "combination",
                "user_mentioned_items": ["魚油", "紅麴"],
                "confirmed_user_items": [],
                "negated_user_items": [],
                "requested_pair_items": ["魚油", "紅麴"],
            },
            "error": None,
        },
    }
    report = generate_interaction_report(pipeline_result)
    assert report["interaction_warnings"]
    assert report["interaction_warnings"][0]["subject"] == "魚油"


def test_profile_personalization_field_still_present_not_regressed():
    pipeline_result = _pure_interaction_pipeline_result("我現在有吃魚油，需要注意什麼？")
    report = generate_demo_report(pipeline_result)
    assert "profile_reminder_items" in report or "ai_summary" in report
