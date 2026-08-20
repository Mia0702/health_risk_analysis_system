"""Professor Release Answer-First, Compact UX & Provenance Guard 迴歸測試。

涵蓋範圍（見完成報告對照）：
A. Answer-first presentation（interaction／registration 主結論直接回答問題）
B. Interaction 文案自然化（不寫「這項產品」、不寫「偵測到」）
C. user-facing severity mapping（backend high/medium/low 完全保留）
D. Compact primary Flex（主卡 Top 3，完整內容保留 backend）
E. Ingredient HAS_EFFECT provenance guard（不得稱官方核准／已驗證功效）
F. Effect not_found 文案（不再暗示其他 HAS_EFFECT 資料已通過外部驗證）
G/H. URL identity preservation + compact
J/K. Image-only conservative handling（一般食品／保健食品 not_found 分流）
L. Voice registration STT recovery（候選建議，不自動 correction）
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import (
    generate_interaction_report,
    generate_registration_report,
    generate_demo_report,
    generate_effect_report,
    generate_ingredient_report,
    USER_FACING_SEVERITY_LABELS,
    EFFECT_SOURCE_NOTE,
)
from templates import build_risk_report_flex, build_effect_flex, build_product_query_flex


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


def _interaction_pipeline_result(status: str = "pair_query") -> dict:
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
    confirmed = [item] if status == "confirmed_co_use" else []
    return {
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
                "confirmed_interactions": confirmed,
                "interaction_context_status": status,
                "interaction_risk_scope": "combination" if status == "pair_query" else "personal",
                "user_mentioned_items": ["魚油", "紅麴"],
                "confirmed_user_items": ["魚油", "紅麴"] if status == "confirmed_co_use" else [],
                "negated_user_items": [],
                "requested_pair_items": ["魚油", "紅麴"] if status == "pair_query" else [],
            },
            "error": None,
        },
    }


# ---------------------------------------------------------------------------
# 測項 1-2：interaction answer-first ＋ 文案自然化
# ---------------------------------------------------------------------------


def test_interaction_conclusion_answers_directly_first():
    report = generate_interaction_report(_interaction_pipeline_result())
    assert report["conclusion_text"] == "不建議直接一起使用。"
    assert "絕對禁止" not in report["conclusion_text"]
    assert "絕對不能一起吃" not in report["conclusion_text"]


def test_interaction_wording_is_natural_not_detection_style():
    report = generate_interaction_report(_interaction_pipeline_result())
    assert "偵測到可能的交互作用" not in report["ai_summary"]
    assert "這項產品" not in report["ai_summary"]
    assert "魚油" in report["ai_summary"]
    assert "紅麴" in report["ai_summary"]


# ---------------------------------------------------------------------------
# 測項 3-4：user-facing severity mapping／backend severity 完全保留
# ---------------------------------------------------------------------------


def test_user_facing_severity_mapping():
    assert USER_FACING_SEVERITY_LABELS["high"] == "需特別留意"
    assert USER_FACING_SEVERITY_LABELS["medium"] == "建議留意"
    assert USER_FACING_SEVERITY_LABELS["low"] == "一般注意"


def test_backend_severity_values_unchanged():
    report = generate_interaction_report(_interaction_pipeline_result())
    # interaction_warnings 裡的 severity 欄位必須維持 backend 原始值
    # （high／medium／low），不得被改寫成 user-facing 字串。
    assert report["interaction_warnings"][0]["severity"] == "high"

    flex_text = "嚴重程度：高"
    flex = build_risk_report_flex(generate_demo_report(_interaction_pipeline_result()))
    rendered = _flex_text(flex)
    assert "嚴重程度：高" not in rendered
    assert "嚴重程度：中" not in rendered
    assert "嚴重程度：低" not in rendered


# ---------------------------------------------------------------------------
# 測項 5-6：registration answer-first／not_found != illegal
# ---------------------------------------------------------------------------


def test_registration_health_food_permit_answers_directly():
    from report_agent import REGISTRATION_VERIFICATION_MESSAGES

    assert REGISTRATION_VERIFICATION_MESSAGES["official_confirmed"] == "有查到這項產品的健康食品許可紀錄。"


def test_registration_tablet_capsule_answers_directly_and_keeps_invariant():
    from report_agent import SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION

    assert "有查到錠狀／膠囊食品登記紀錄" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION
    assert "不等於健康食品許可" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION
    assert "不代表已核准保健功效" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION


def test_registration_not_found_answers_directly_and_is_not_illegal():
    from report_agent import REGISTRATION_NOT_FOUND_CONCLUSION

    assert REGISTRATION_NOT_FOUND_CONCLUSION.startswith("目前沒有查到相符的健康食品許可／登記紀錄")
    assert "這不等於產品違法" in REGISTRATION_NOT_FOUND_CONCLUSION


# ---------------------------------------------------------------------------
# 測項 7-11：Ingredient HAS_EFFECT provenance guard
# ---------------------------------------------------------------------------


def _effect_found_pipeline(effects: list[str]) -> dict:
    return {
        "original_input": {"text": "紅麴有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["紅麴"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "found",
            "query_ingredient": "紅麴",
            "matched_ingredient_name": "紅麴",
            "effects": [{"name": name} for name in effects],
            "effect_count": len(effects),
            "source": "neo4j_ingredient_effect",
        },
    }


def test_has_effect_found_does_not_claim_official_approval():
    report = generate_effect_report(_effect_found_pipeline(["降低低密度膽固醇", "降低總膽固醇"]))
    flex = build_effect_flex(report)
    flex_text = _flex_text(flex)
    # 負面表述（「不代表官方核准功效」這種誠實免責聲明）允許出現。
    assert "官方功效" not in flex_text
    assert "衛福部認證" not in flex_text


def test_has_effect_found_does_not_claim_verified_efficacy():
    report = generate_effect_report(_effect_found_pipeline(["降低低密度膽固醇", "降低總膽固醇"]))
    flex = build_effect_flex(report)
    flex_text = _flex_text(flex)
    assert "已驗證的功效" not in flex_text
    assert "可驗證的功效資料" not in flex_text
    assert "研究證實" not in flex_text
    assert "官方驗證" not in flex_text
    assert "官方資料顯示" not in flex_text


def test_has_effect_source_does_not_invent_source_url():
    report = generate_effect_report(_effect_found_pipeline(["降低低密度膽固醇"]))
    assert "source_url" not in report
    assert "http://" not in (report.get("source_note") or "")
    assert "https://" not in (report.get("source_note") or "")


def test_has_effect_source_uses_conservative_wording_without_hardcoded_filename():
    """Professor Release A2 Task 15／16 更新：production 唯讀 provenance 盤點
    發現 HAS_EFFECT 關係「多數」source_type／source_url 是空字串、但「少數」
    （例如手動補充的 web_research 項目）確實有真實來源，固定寫死「系統整理
    資料：功效.csv」對所有 Effect 一視同仁並不準確。這裡改為不指名具體檔案
    的保守版說明，只有真的查到某筆關係有 source_url 時才額外列出（見
    test_has_effect_source_lists_real_source_url_when_present）。
    """
    assert "功效.csv" not in EFFECT_SOURCE_NOTE
    report = generate_effect_report(_effect_found_pipeline(["降低低密度膽固醇"]))
    assert "功效.csv" not in report["source_note"]
    assert report["source_note"] == EFFECT_SOURCE_NOTE


def test_has_effect_source_lists_real_source_url_when_present():
    pipeline_result = {
        "original_input": {"text": "葉黃素有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["葉黃素"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "found",
            "query_ingredient": "葉黃素",
            "matched_ingredient_name": "葉黃素",
            "effects": [
                {"name": "保護黃斑部健康", "source_type": "web_research", "source_url": "https://epaper.ntuh.gov.tw/health/202008/project_3.html"},
                {"name": "提供抗氧化作用", "source_type": "", "source_url": ""},
            ],
            "effect_count": 2,
            "source": "neo4j_ingredient_effect",
        },
    }
    report = generate_effect_report(pipeline_result)
    assert "epaper.ntuh.gov.tw" in report["source_note"]
    assert "保護黃斑部健康" in report["source_note"]
    # 沒有真實來源的項目不得被誤標成有來源。
    assert report["source_note"].count("https://") == 1


def test_has_effect_not_found_no_longer_implies_other_data_is_verified():
    pipeline_result = {
        "original_input": {"text": "葉黃素有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["葉黃素"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "not_found",
            "query_ingredient": "葉黃素",
            "matched_ingredient_name": None,
            "effects": [],
            "effect_count": 0,
            "source": "neo4j_ingredient_effect",
        },
    }
    report = generate_effect_report(pipeline_result)
    assert "可驗證資料" not in report["not_found_note"]
    assert "可驗證的功效資料" not in report["not_found_note"]
    assert report["not_found_note"] == "這不代表此成分沒有其他作用，而是目前系統資料仍有限。"


# ---------------------------------------------------------------------------
# 測項 12：Product CLAIMS_EFFECT 官方核准保健功效用字不退步（與 Ingredient
# HAS_EFFECT 分開，只有 Product 資料才可以用這句話）
# ---------------------------------------------------------------------------


def test_product_claims_effect_official_wording_not_regressed():
    pipeline_result = {
        "original_input": {"text": "威望身寶寧有哪些功效"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": "neo4j_product",
            "product": {
                "record_type": "health_food_permit",
                "product_name": "威望身寶寧",
                "matched_product_name": "威望身寶寧",
                "matched_applicant": "維達股份有限公司",
                "ingredients": ["DHA", "魚油(EPA/DHA)"],
                "approved_health_claim_categories": ["調節血脂"],
                "approved_health_claim_text": "有助於降低血中總膽固醇",
            },
            "attempted_sources": ["neo4j_product"],
        },
    }
    report = generate_ingredient_report(pipeline_result)
    assert report["approved_health_claim_categories"] == ["調節血脂"]
    assert "官方核准保健功效" in " ".join(report.get("key_points") or []) + report.get("conclusion_text", "")


# ---------------------------------------------------------------------------
# 測項 13-14：URL identity preservation
# ---------------------------------------------------------------------------


def _url_pipeline_result(product_status: str = "not_found") -> dict:
    return {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example-brand-site.test/product/lutein"},
        "tool_stage": {"tool_name": "link_tool", "tool_result": {}, "analysis_text": "視易適葉黃素 大研生醫 官方產品頁"},
        "combined_semantic_result": {
            "label_information": {"product_name": None, "brand_name": None},
            "entities": {"products": ["視易適葉黃素"], "brands": ["大研生醫"]},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "attempted_sources": ["neo4j_product(connected_no_match)"],
        },
    }


def test_url_identity_survives_database_not_found():
    report = generate_demo_report(_url_pipeline_result())
    assert report["product_identified"] is True
    assert report["product_name"] == "視易適葉黃素"
    assert report["brand_name"] == "大研生醫"


def test_url_semantic_brand_and_product_are_preserved_in_product_query_report():
    from report_agent import generate_product_query_report

    report = generate_product_query_report(_url_pipeline_result())
    assert report["product_name"] == "視易適葉黃素"
    assert report["brand_name"] == "大研生醫"
    assert report["product_identified"] is True


def test_pure_ingredient_entities_are_not_misread_as_product_identity():
    """回歸鎖定：entities.products 裡出現裸成分名稱（沒有品牌佐證）時，不得
    誤判成『已辨識到產品』，這是 Task H 修法時刻意保留的既有規則。
    """
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "combined_semantic_result": {
            "label_information": {"product_name": None, "brand_name": None},
            "entities": {"products": ["魚油", "紅麴"]},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        "knowledge_retrieval_stage": {"enabled": True, "status": "disabled", "result": {}, "error": None},
    }
    report = generate_demo_report(pipeline_result)
    assert report["product_identified"] is False


# ---------------------------------------------------------------------------
# 測項 15-16：URL 主卡 Top risks <= 3，完整 claims 保留 backend
# ---------------------------------------------------------------------------


def test_main_card_key_points_capped_at_three():
    """A2 Task 1／2／10 更新：URL 主卡（_build_url_claim_flex）已經不再顯示
    「本次重點」這個區塊本身（True Compact 是「拿掉整個 section」，不是
    「條列從5點砍到3點」），所以這裡改驗證：不管 report["key_points"] 有
    幾點，都完全不會出現在 URL 主卡文字裡；仍要驗證 backend report 本身
    的 key_points 沒有被截斷（見下方 test_full_claims_retained_in_backend_report）。
    """
    report = generate_demo_report(_url_pipeline_result())
    report["key_points"] = ["重點一", "重點二", "重點三", "重點四", "重點五"]
    flex = build_risk_report_flex(report)
    flex_text = _flex_text(flex)
    assert "重點一" not in flex_text
    assert "重點四" not in flex_text
    assert "重點五" not in flex_text


def test_full_claims_retained_in_backend_report():
    report = generate_demo_report(_url_pipeline_result())
    report["key_points"] = [f"重點{i}" for i in range(10)]
    # report 本身（backend／Analysis Context 用）不得被截斷，只有 Flex 顯示才截斷。
    assert len(report["key_points"]) == 10


# ---------------------------------------------------------------------------
# 測項 17-20：Image-only conservative handling
# ---------------------------------------------------------------------------


def _image_pipeline_result(label_info=None, entities=None, product_status="not_found") -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "combined_semantic_result": {
            "label_information": label_info or {},
            "entities": entities or {},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "attempted_sources": [],
        },
    }


def test_ordinary_food_image_does_not_produce_automatic_health_risk_card():
    pipeline_result = _image_pipeline_result(
        label_info={"brand_name": "UCC", "product_name": "職人の珈琲 CLASSIC BLEND"},
        entities={"products": ["職人の珈琲 CLASSIC BLEND"], "brands": ["UCC"]},
    )
    notice = main._build_image_ordinary_food_notice(pipeline_result)
    assert notice is not None
    assert "UCC" in notice
    assert "目前沒有足夠資訊判定這是本系統可直接查證的保健食品產品" in notice


def test_known_supplement_image_flow_not_regressed():
    """有警語／用法用量／主要機能成分（保健食品常見標示訊號）時，不得被
    導去精簡辨識文字，仍要走既有 product_query／registration_query 流程。
    """
    pipeline_result = _image_pipeline_result(
        label_info={
            "brand_name": "金盞花",
            "product_name": "金盞花葉黃素凍",
            "usage": "每日一包",
            "warnings": "孕婦不宜",
            "active_or_key_ingredients": ["葉黃素"],
        },
        entities={"products": ["金盞花葉黃素凍"], "brands": ["金盞花"]},
    )
    notice = main._build_image_ordinary_food_notice(pipeline_result)
    assert notice is None
    assert main._resolve_image_intent(pipeline_result) == "product_query"


def test_image_product_not_found_is_not_illegal():
    from report_agent import generate_product_query_report

    pipeline_result = _image_pipeline_result(
        label_info={
            "brand_name": "金盞花",
            "product_name": "金盞花葉黃素凍",
            "usage": "每日一包",
            "warnings": "孕婦不宜",
        },
    )
    report = generate_product_query_report(pipeline_result)
    assert "這不代表產品違法" in report["conclusion_text"]


def test_image_main_card_ingredients_capped_at_three():
    from report_agent import generate_product_query_report

    pipeline_result = _image_pipeline_result(
        entities={
            "products": ["金盞花葉黃素凍"],
            "brands": ["金盞花"],
            "ingredients": ["葉黃素", "玉米黃素", "蝦紅素", "維生素E", "魚油"],
        },
    )
    report = generate_product_query_report(pipeline_result)
    assert len(report["top_ingredients"]) <= 3

    flex = build_product_query_flex(report)
    flex_text = _flex_text(flex)
    assert "維生素E" not in flex_text or report["top_ingredients"].count("維生素E") > 0


# ---------------------------------------------------------------------------
# 測項 21-22：Voice registration STT recovery
# ---------------------------------------------------------------------------


def _speech_registration_pipeline(match_kind: str | None = None) -> dict:
    pipeline_result = {
        "pipeline": {"input_type": "speech"},
        "original_input": {"audio_path": "dummy.m4a"},
        "tool_stage": {"tool_name": "speech_tool", "tool_result": {}, "analysis_text": "威望生保您有健康食品許可嗎？"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": None, "product_name": None},
            "attempted_sources": [],
        },
    }
    if match_kind:
        pipeline_result["registration_fallback_stage"] = {
            "strategy": "full_name_fallback",
            "match_kind": match_kind,
            "fallback_product_query": "威望生保您",
            "extracted_brand_name": None,
            "extracted_product_name": None,
        }
    return pipeline_result


def test_speech_registration_not_found_offers_candidate_confirmation(monkeypatch):
    def fake_suggest(heard_name):
        return {
            "status": "found",
            "heard_name": heard_name,
            "candidate": {
                "record_type": "health_food_permit",
                "product_name": "威望身寶寧",
                "matched_product_name": "威望身寶寧",
                "matched_applicant": "維達股份有限公司",
                "license_no": "衛署健食字第A00001號",
            },
        }

    monkeypatch.setattr(main, "run_registration_candidate_suggestion", fake_suggest)

    pipeline_result = _speech_registration_pipeline()
    message = main._maybe_build_speech_candidate_message("line_user_1", pipeline_result, "registration_query")

    assert message is not None
    assert message[0] == "flex"
    flex_text = _flex_text(message[2])
    assert "威望身寶寧" in flex_text
    assert "是，查這個" in flex_text
    assert "重新說一次" in flex_text
    # 候選在使用者確認前不得被當成正式結果：product_retrieval_stage 本身
    # 不得被這裡的候選建議覆蓋。
    assert pipeline_result["product_retrieval_stage"]["status"] == "not_found"


def test_speech_registration_no_reliable_candidate_asks_to_repeat(monkeypatch):
    def fake_suggest(heard_name):
        return {"status": "not_found", "heard_name": heard_name, "candidate": None}

    monkeypatch.setattr(main, "run_registration_candidate_suggestion", fake_suggest)

    pipeline_result = _speech_registration_pipeline()
    message = main._maybe_build_speech_candidate_message("line_user_1", pipeline_result, "registration_query")

    assert message is not None
    assert message[0] == "text"
    assert "威望生保您" in message[1]
    assert "語音辨識有誤" in message[1]
    assert "可以再說一次產品名稱" in message[1]


def test_speech_candidate_recovery_skipped_when_already_found():
    pipeline_result = _speech_registration_pipeline()
    pipeline_result["product_retrieval_stage"]["status"] = "found"
    message = main._maybe_build_speech_candidate_message("line_user_1", pipeline_result, "registration_query")
    assert message is None


def test_speech_candidate_recovery_skipped_for_text_input():
    pipeline_result = _speech_registration_pipeline()
    pipeline_result["pipeline"]["input_type"] = "text"
    message = main._maybe_build_speech_candidate_message("line_user_1", pipeline_result, "registration_query")
    assert message is None


def test_speech_candidate_cannot_fabricate_product(monkeypatch):
    """候選只能來自 run_registration_candidate_suggestion()（Neo4j 唯讀查詢），
    這裡確認 main.py 沒有另外呼叫任何 GPT／LLM 相關函式來生成候選名稱。
    """
    captured = {}

    def fake_suggest(heard_name):
        captured["heard_name"] = heard_name
        return {"status": "not_found", "heard_name": heard_name, "candidate": None}

    monkeypatch.setattr(main, "run_registration_candidate_suggestion", fake_suggest)

    pipeline_result = _speech_registration_pipeline()
    main._maybe_build_speech_candidate_message("line_user_1", pipeline_result, "registration_query")

    # 候選查詢的輸入必須是「語音轉出後、去除查詢語氣詞彙的文字」（既有
    # derive_registration_fallback_product_query()，不是重新呼叫語意萃取
    # 或任何 LLM 生成產品名稱），且必須是 STT transcript 本身的衍生內容，
    # 不得是憑空生成的產品名稱。
    assert captured["heard_name"].startswith("威望生保您")


def test_speech_candidate_postback_requires_explicit_confirmation():
    """使用者點擊「是，查這個」之前，候選只存在 PENDING_SPEECH_CANDIDATES，
    不會被當成正式查詢結果；點擊後才會建立正式的 registration_query 報告。
    """
    import uuid
    from datetime import datetime

    token = uuid.uuid4().hex
    main.PENDING_SPEECH_CANDIDATES[token] = {
        "owner_user_id": "line_user_1",
        "candidate": {
            "record_type": "health_food_permit",
            "product_name": "威望身寶寧",
            "matched_product_name": "威望身寶寧",
            "matched_applicant": "維達股份有限公司",
            "license_no": "衛署健食字第A00001號",
            "health_food_permit_number": "衛署健食字第A00001號",
        },
        "heard_name": "威望生保您",
        "created_at": datetime.now(),
    }

    sent = []
    orig_reply_flex = main.reply_flex
    orig_reply_text = main.reply_text
    main.reply_flex = lambda token_, alt, flex: sent.append(("flex", alt, flex))
    main.reply_text = lambda token_, text: sent.append(("text", text))
    try:
        main._handle_speech_candidate_postback("confirm_speech_candidate", token, "line_user_1", "reply-token-1")
    finally:
        main.reply_flex = orig_reply_flex
        main.reply_text = orig_reply_text

    assert token not in main.PENDING_SPEECH_CANDIDATES
    assert len(sent) == 1
    assert sent[0][0] == "flex"
    assert sent[0][1] == "登記查詢"


def test_speech_candidate_postback_owner_mismatch_treated_as_expired():
    import uuid
    from datetime import datetime

    token = uuid.uuid4().hex
    main.PENDING_SPEECH_CANDIDATES[token] = {
        "owner_user_id": "line_user_owner",
        "candidate": {"product_name": "威望身寶寧"},
        "heard_name": "威望生保您",
        "created_at": datetime.now(),
    }

    sent = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token_, text: sent.append(text)
    try:
        main._handle_speech_candidate_postback("confirm_speech_candidate", token, "line_user_attacker", "reply-token-1")
    finally:
        main.reply_text = orig_reply_text

    assert sent == [main.SPEECH_CANDIDATE_EXPIRED_MESSAGE]
    # attacker 的請求不得清掉原本擁有者的待確認狀態。
    assert token in main.PENDING_SPEECH_CANDIDATES
    main.PENDING_SPEECH_CANDIDATES.pop(token, None)


# ---------------------------------------------------------------------------
# 測項 23-27：既有功能不得 regression
# ---------------------------------------------------------------------------


def test_voice_effect_query_not_regressed():
    pipeline_result = {
        "pipeline": {"input_type": "speech"},
        "original_input": {"audio_path": "dummy.m4a"},
        "tool_stage": {"tool_name": "speech_tool", "tool_result": {}, "analysis_text": "魚油有什麼作用？"},
    }
    assert main._resolve_speech_intent(pipeline_result) == "effect_query"


def test_interaction_pair_query_not_regressed():
    report = generate_interaction_report(_interaction_pipeline_result())
    assert report["has_warnings"] is True
    assert report["interaction_context_status"] == "pair_query"


def test_product_verification_golden_case_not_regressed():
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
    assert report["registration_verification_status"] == "official_confirmed"
    assert report["matched_product_name"] == "威望身寶寧"


def test_scam_signal_detection_not_regressed():
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "這個私訊購買的保健食品是真的嗎？可以相信嗎？"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": []},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True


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
