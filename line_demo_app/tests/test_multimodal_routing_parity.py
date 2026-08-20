"""Professor Release Multimodal Routing Parity Patch 迴歸測試。

背景（唯讀稽核發現的問題）：main.py 的 _run_image_analysis_and_push()／
_run_speech_analysis_and_push()／_run_link_analysis_and_push() 三條
multimodal flow 過去都固定把 intent 寫死成 "general"，語音「魚油有什麼
作用？」不會像文字輸入一樣進 effect_query／interaction_query／
registration_query／claim_analysis_query；圖片與純網址也一律套用同一張
「保健食品風險分析」卡；_is_scam_signal() 只檢查 original_input（image／
speech／link 這三種 input_type 完全沒有文字內容），純網址頁面即使擷取到
「三天降血壓」「名醫推薦」等可疑訊號也不會被掃描到。

本輪修法：
- Task A：新增 main.py::_resolve_speech_intent()，直接重用既有
  classify_intent(transcript)，不複製一套 speech 專用分類器。
- Task B：新增 main.py::_resolve_image_intent()，保守依語意萃取結果 routing
  （product_query／ingredient_query／general），不得自動宣稱
  registration_query。
- Task C：新增 main.py::_resolve_link_intent()，純網址依語意萃取結果與
  既有 classify_intent() 判斷（product_query／claim_analysis_query／
  general）。
- Task D：新增 report_agent.py::_extract_scam_scan_text()，把
  tool_stage.analysis_text 併入 _is_scam_signal()／_detect_scam_signals()
  的掃描文字，讓語音／網址內容也有機會被掃描到，不新增另一套判斷規則。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import (
    generate_demo_report,
    generate_registration_report,
    generate_interaction_report,
    build_official_provenance_lines,
)


def _pipeline_with_analysis_text(analysis_text: str, input_type: str = "speech", original_input=None) -> dict:
    return {
        "pipeline": {"input_type": input_type},
        "original_input": original_input or {},
        "tool_stage": {"tool_name": f"{input_type}_tool", "tool_result": {}, "analysis_text": analysis_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {},
                }
            }
        },
        "product_retrieval_stage": {"status": "skipped", "source": None, "product": None, "attempted_sources": []},
    }


# ---------------------------------------------------------------------------
# Task A 測項 1-4：Voice intent parity
# ---------------------------------------------------------------------------


def test_voice_transcript_effect_question_resolves_effect_query():
    pipeline_result = _pipeline_with_analysis_text("魚油有什麼作用？")
    assert main._resolve_speech_intent(pipeline_result) == "effect_query"


def test_voice_transcript_interaction_question_resolves_interaction_query():
    pipeline_result = _pipeline_with_analysis_text("魚油和紅麴可以一起吃嗎？")
    assert main._resolve_speech_intent(pipeline_result) == "interaction_query"


def test_voice_transcript_registration_question_resolves_registration_query():
    pipeline_result = _pipeline_with_analysis_text("威望身寶寧有健康食品許可嗎？")
    assert main._resolve_speech_intent(pipeline_result) == "registration_query"


def test_voice_scam_phrase_resolves_claim_analysis_and_triggers_scam_signal():
    text = "這個廣告說三天就能降血壓，是真的嗎？"
    pipeline_result = _pipeline_with_analysis_text(text)
    intent = main._resolve_speech_intent(pipeline_result)
    assert intent == "claim_analysis_query"

    # is_scam_signal 必須能讀到 STT transcript（tool_stage.analysis_text），
    # 不能因為 original_input 對 speech 沒有文字欄位就永遠是 False。
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True


def test_voice_empty_transcript_falls_back_to_general():
    pipeline_result = _pipeline_with_analysis_text("")
    assert main._resolve_speech_intent(pipeline_result) == "general"


# ---------------------------------------------------------------------------
# Task B 測項 5-7：Image routing
# ---------------------------------------------------------------------------


def _image_pipeline(label_info=None, entities=None) -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
        "combined_semantic_result": {
            "label_information": label_info or {},
            "entities": entities or {},
            "claims": [],
        },
    }


def test_image_with_clear_product_identity_resolves_product_query():
    pipeline_result = _image_pipeline(label_info={"brand_name": "威望", "product_name": "身寶寧"})
    assert main._resolve_image_intent(pipeline_result) == "product_query"


def test_image_with_only_ingredient_label_resolves_ingredient_query():
    pipeline_result = _image_pipeline(entities={"ingredients": ["魚油"]})
    assert main._resolve_image_intent(pipeline_result) == "ingredient_query"


def test_image_with_no_structured_info_resolves_general_not_registration():
    pipeline_result = _image_pipeline()
    intent = main._resolve_image_intent(pipeline_result)
    assert intent == "general"
    assert intent != "registration_query"


def test_image_product_identity_does_not_auto_claim_registration_query():
    """即使圖片明確辨識出產品名稱，也不得自動判成 registration_query
    （查證合法性需要使用者明確的查證意圖，不是圖片裡有產品名稱就足夠）。
    """
    pipeline_result = _image_pipeline(entities={"products": ["威望身寶寧"]})
    assert main._resolve_image_intent(pipeline_result) != "registration_query"
    assert main._resolve_image_intent(pipeline_result) == "product_query"


# ---------------------------------------------------------------------------
# Task C 測項 8-13：URL routing ＋ scam signal 讀取擷取內容
# ---------------------------------------------------------------------------


def _link_pipeline(analysis_text="", label_info=None, entities=None, product_stage=None, status="success") -> dict:
    result = {
        "status": status,
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example.com/test-page"},
        "tool_stage": {"tool_name": "link_tool", "tool_result": {}, "analysis_text": analysis_text},
        "combined_semantic_result": {
            "label_information": label_info or {},
            "entities": entities or {},
            "claims": [],
        },
        "product_retrieval_stage": product_stage
        or {"status": "skipped", "source": None, "product": None, "attempted_sources": []},
    }
    return result


def test_url_product_page_resolves_product_query():
    pipeline_result = _link_pipeline(
        analysis_text="大研生醫德國頂級魚油產品介紹頁",
        label_info={"brand_name": "大研生醫", "product_name": "德國頂級魚油"},
    )
    assert main._resolve_link_intent(pipeline_result) == "product_query"


def test_url_general_article_does_not_misclassify_as_registration_or_scam():
    pipeline_result = _link_pipeline(analysis_text="魚油是一種常見的保健食品，主要來源是深海魚類。")
    intent = main._resolve_link_intent(pipeline_result)
    assert intent == "general"
    assert intent != "registration_query"

    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is False


def test_url_suspicious_page_content_can_trigger_claim_analysis_routing():
    pipeline_result = _link_pipeline(
        analysis_text="本產品號稱三天就能降血壓、清血管，還有名醫推薦，今天最後一天買一送一。"
    )
    assert main._resolve_link_intent(pipeline_result) == "claim_analysis_query"


def test_url_suspicious_page_content_with_explicit_question_triggers_scam_signal():
    """頁面內容本身若帶有明確的『是不是詐騙／真的假的』疑問句式（常見於
    帶見證／FAQ 話術的可疑廣告頁），必須有機會觸發 is_scam_signal，不能
    因為使用者只傳了一個網址、original_input 沒有文字內容，就永遠是 False。
    """
    pipeline_result = _link_pipeline(
        analysis_text=(
            "本產品號稱三天就能降血壓、清血管，還有名醫推薦，今天最後一天買一送一。"
            "常見問題：這是真的嗎？會不會是詐騙？"
        )
    )
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True


def test_url_fetch_failure_does_not_trigger_scam_and_resolver_does_not_crash():
    pipeline_result = _link_pipeline(analysis_text="", status="failed")
    pipeline_result["error"] = {"stage": "link_tool", "type": "FetchError", "message": "無法連線至該網址"}

    # resolver 本身不得因為缺少文字內容而崩潰。
    intent = main._resolve_link_intent(pipeline_result)
    assert intent == "general"

    from report_agent import is_pipeline_failed, build_failure_notice

    assert is_pipeline_failed(pipeline_result) is True
    notice = build_failure_notice(pipeline_result)
    assert "違法" not in notice
    assert "詐騙" not in notice
    assert "不安全" not in notice


def test_url_not_found_product_does_not_trigger_scam():
    pipeline_result = _link_pipeline(
        analysis_text="這是一篇介紹保健食品挑選原則的一般文章。",
        product_stage={"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    )
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is False
    assert "違法" not in report["conclusion_text"].replace("這不等於產品違法", "")


def test_brand_website_is_not_shown_as_tfda_official_source():
    """網址擷取到的產品資訊（沒有真實 source_dataset_id，因為不是從
    Neo4j Product/SupplementProduct 查到的）不得被顯示成官方來源；
    build_official_provenance_lines() 本身本輪未修改，這裡鎖定既有行為。
    """
    link_derived_product = {
        "product_name": "德國頂級魚油",
        "matched_product_name": "德國頂級魚油",
        "brand_name": "大研生醫",
        # 刻意沒有 source_dataset_id：這筆資料只是網頁擷取結果，不是官方資料集。
    }
    lines = build_official_provenance_lines(link_derived_product)
    assert lines is None


# ---------------------------------------------------------------------------
# 測項 14-18：既有文字流程不得 regression
# ---------------------------------------------------------------------------


def test_text_effect_query_not_regressed():
    from intent_classifier import classify_intent

    assert classify_intent("魚油有什麼作用？") == "effect_query"


def test_text_interaction_not_regressed():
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


def test_text_product_verification_not_regressed():
    pipeline_result = {
        "original_input": {"text": "威望身寶寧有健康食品許可嗎？"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": "neo4j_product",
            "product": {
                "record_type": "health_food_permit",
                "product_name": "威望身寶寧",
                "matched_product_name": "威望身寶寧",
                "matched_applicant": "維達股份有限公司",
                "license_no": "衛署健食字第A00001號",
                "health_food_permit_number": "衛署健食字第A00001號",
                "source_dataset_id": 6951,
                "source_info_id": 19,
            },
            "attempted_sources": ["neo4j_product"],
        },
        "registration_tfda_verification_stage": {
            "status": "found",
            "tfda_product": {
                "matched_product_name": "威望身寶寧",
                "matched_applicant": "維達股份有限公司",
                "health_food_permit_number": "衛署健食字第A00001號",
                "cache_updated_at": "2026-08-01",
            },
            "tfda_verification_attempted": True,
            "tfda_verification_status": "found",
            "tfda_verification_mode": "official_cache",
        },
    }
    report = generate_registration_report(pipeline_result)
    assert "健康食品許可" in report["conclusion_text"]


def test_profile_negation_precedence_not_regressed():
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "我沒有吃紅麴，只吃魚油"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["魚油", "紅麴"]},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {
                "query": {"subjects": ["魚油"], "objects": [], "raw_text": "我沒有吃紅麴，只吃魚油"},
                "interaction_results": [],
                "potential_interactions": [],
                "assessed_interactions": [],
                "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": ["魚油"],
                "confirmed_user_items": [],
                "negated_user_items": ["紅麴"],
                "requested_pair_items": [],
            },
            "error": None,
        },
        "user_profile_context": {
            "profile_available": True,
            "profile_source": "line_self_reported",
            "profile_last_reviewed_at": "2026-08-01T00:00:00+00:00",
            "current_supplements": ["紅麴"],
            "chronic_conditions": [],
            "allergies": [],
            "special_conditions": [],
            "medication_or_diet_notes": [],
        },
    }
    report = generate_demo_report(pipeline_result)
    assert report["confirmed_interactions"] == []
    assert report["interaction_score_contribution"] == 0


def test_existing_scam_warning_text_flow_not_regressed():
    real_repro_text = (
        "我在LINE群組看到『血管清道夫魚油王』，"
        "說吃三天就能降血壓、清血管，"
        "還有名醫推薦，今天最後一天買一送一，"
        "這是真的嗎？會不會是詐騙？"
    )
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": real_repro_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {
                            "claim_text": "吃三天就能降血壓、清血管",
                            "subject": "血管清道夫魚油王",
                            "claimed_effect": "降血壓、清血管",
                            "claim_category": "medical_efficacy",
                            "certainty_level": "high",
                            "possible_red_flags": ["醫療效能宣稱"],
                        }
                    ],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["血管清道夫魚油王"]},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True
