"""Professor Release Round B.2.8 — Compact General Health Answer + Foreign
Product Boundary Handling。

真實 LINE E2E 發現兩個問題：

A. 簡單的「是否需要補充保健品」問題（例如「我如果平常有吃魚，還需要吃
   魚油保健品嗎？」）掉入超長的 generate_demo_report()／
   build_risk_report_flex() 完整風險報告——因為這類句子大多沒有命中
   intent_classifier.py 任何關鍵字，落到 general intent。

B. 外國產品／非台灣健康食品類別的產品（例如「強力わかもと」）：兩張照片
   後問「這個算是保健食品嗎？功效是什麼？」，classify_intent() 關鍵字
   命中數平手時依 INTENT_PRIORITY 判成 effect_query（優先序高於
   health_food_query），generate_effect_report() 呼叫
   _extract_query_ingredient_for_effect() 把 bundle 的第一個成分當成
   查詢對象，完全沒有回答產品本身，答非所問。

本輪原則（Section 0）：Answer-first／Product question remains
product-level／Not found != illegal／Not found in TFDA != foreign
product has no official classification／Foreign classification != Taiwan
health-food permit／不 invent foreign regulatory status／不 hardcode
WAKAMOTO 產品名稱做 business logic／不修改 Neo4j／Supabase／HAS_EFFECT／
Interaction engine／Multi-image lifecycle／Profile／Scam engine／URL
target-scoping／不匯入 CSV/Excel／不建立新的醫藥知識庫。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
import researcher_agent


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()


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


def _push_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda user_id, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _reply_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    return sent


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _fake_product_retrieval_not_found(brand_name=None, product_name=None):
    return {
        "status": "not_found", "source": None, "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product", "neo4j_supplement_product"],
    }


def _fake_knowledge_retrieval_disabled(semantic_input, save_outputs=False):
    return {"knowledge_status": "disabled", "interaction_results": [], "query": {"subjects": [], "objects": []}}


def _patch_retrieval(monkeypatch, product_fn=None, knowledge_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", knowledge_fn or _fake_knowledge_retrieval_disabled)


def _use_real_knowledge_retrieval(monkeypatch):
    monkeypatch.setattr(main, "run_knowledge_retrieval", researcher_agent.run_knowledge_retrieval)


def _fake_question_semantic_extraction(monkeypatch, entities_by_question=None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _text_pipeline_result(user_text, *, brand=None, product=None, ingredients=None):
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": user_text},
        "tool_stage": {"tool_name": "text_tool", "tool_result": {}, "analysis_text": user_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product, "brand_name": brand,
                "active_or_key_ingredients": ingredients or [],
            },
            "entities": {
                "ingredients": ingredients or [],
                "products": [product] if product else [],
                "brands": [brand] if brand else [],
            },
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _image_pipeline_result(*, brand=None, product=None, ingredients=None, raw_text="營養標示 成分"):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": raw_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product, "brand_name": brand,
                "active_or_key_ingredients": ingredients or [],
            },
            "entities": {"ingredients": ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _create_recent_analysis(monkeypatch, user_id="u1", **kwargs):
    _patch_retrieval(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    product_name = kwargs.pop("product_name", "配方時代85%高濃度頂級魚油")
    kwargs.setdefault("brand", "配方時代")
    pipeline_result = _text_pipeline_result(product_name, product=product_name, **kwargs)
    main._push_pipeline_report_with_intent(user_id, pipeline_result, "product_query")
    assert user_id in main.RECENT_ANALYSIS_BY_OWNER
    return push_sent


def _run_wakamoto_bundle(monkeypatch, user_text="這個算是保健食品嗎？功效是什麼？", raw_text="強力わかもと わかもと製薬 医薬部外品"):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="わかもと製薬", product="強力わかもと",
            ingredients=["アスペルギルス・オリゼーNK菌培養末"],
            raw_text=raw_text,
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", user_text, bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks()
    )
    return push_sent


# ---------------------------------------------------------------------------
# A. General supplement need（測項 1-6）
# ---------------------------------------------------------------------------


def test_a1_fish_supplement_need_compact_answer(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result("我如果平常有吃魚，還需要另外補充魚油嗎？")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "flex"
    assert message[1] == "一般保健諮詢"
    text = _flex_text(message[2])
    assert "是否需要補充" in text


def test_a2_no_full_risk_report_sections(monkeypatch):
    pipeline_result = _text_pipeline_result("我平常有吃魚，還需要另外吃魚油嗎？")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    text = _flex_text(message[2])
    for forbidden in ("AI 分析摘要", "本次重點", "呷安心建議", "詳細產品資訊", "法規提醒"):
        assert forbidden not in text


def test_a3_no_invented_dosage_number(monkeypatch):
    pipeline_result = _text_pipeline_result("已經有吃魚了還需要魚油嗎？")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    text = _flex_text(message[2])
    import re
    assert re.search(r"每週\s*\d+\s*次", text) is None
    assert re.search(r"一週\s*\d+\s*次", text) is None


def test_a4_does_not_misclassify_scam(monkeypatch):
    from intent_classifier import classify_intent
    intent = classify_intent("這保健食品可以根治糖尿病，不用吃藥，是不是詐騙？")
    assert intent != "general"
    pipeline_result = _text_pipeline_result("這保健食品可以根治糖尿病，不用吃藥，是不是詐騙？")
    message = main._build_outgoing_message(pipeline_result, intent, "u1")
    assert message[1] != "一般保健諮詢"


def test_a5_does_not_misclassify_interaction(monkeypatch):
    from intent_classifier import classify_intent
    intent = classify_intent("魚油可以跟紅麴一起吃嗎")
    assert intent == "interaction_query"


def test_a6_named_product_still_normal_pipeline(monkeypatch):
    pipeline_result = _text_pipeline_result("大研生醫魚油平常吃魚還需要額外補充嗎", brand="大研生醫", product="大研生醫魚油")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    # 有具體產品身分時，不得被本輪新增的 compact 攔截，維持既有 general 行為。
    assert message[1] != "一般保健諮詢"


# ---------------------------------------------------------------------------
# B. Product-level fallback（測項 7-10）
# ---------------------------------------------------------------------------


def test_b7_product_identity_effect_question_stays_product_level(monkeypatch):
    push_sent = _run_wakamoto_bundle(monkeypatch)
    kind, alt, flex = push_sent[0]
    assert alt == "保健食品查詢"
    text = _flex_text(flex)
    assert "強力わかもと" in text
    assert "わかもと製薬" in text


def test_b8_does_not_become_first_ingredient_effect_query(monkeypatch):
    push_sent = _run_wakamoto_bundle(monkeypatch)
    _, alt, flex = push_sent[0]
    text = _flex_text(flex)
    assert alt != "功效查詢"
    assert "尚未收錄足夠" not in text
    assert "沒有作用資料" not in text


def test_b9_ingredient_only_lutein_still_effect_query(monkeypatch):
    from intent_classifier import classify_intent
    assert classify_intent("葉黃素有什麼作用") == "effect_query"


def test_b10_no_product_identity_does_not_fabricate_product(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(ingredients=["葉黃素"], raw_text="葉黃素 30 毫克")
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個算是保健食品嗎？功效是什麼？", bundle, "token", _FakeBackgroundTasks())
    # 沒有品牌／產品名稱身分時，不得觸發 Task B 的 product-level 覆蓋
    # （沒有東西可以顯示成「產品」），intent 維持原本判斷結果。
    assert bundle["question_intent"] == "effect_query"


# ---------------------------------------------------------------------------
# C. Foreign boundary（測項 11-15）
# ---------------------------------------------------------------------------


def test_c11_db_not_found_not_illegal(monkeypatch):
    push_sent = _run_wakamoto_bundle(monkeypatch)
    _, _, flex = push_sent[0]
    text = _flex_text(flex)
    assert "不代表產品違法" in text
    assert "違法" not in text.replace("不代表產品違法", "")


def test_c12_package_only_classification_not_official(monkeypatch):
    push_sent = _run_wakamoto_bundle(monkeypatch)
    _, _, flex = push_sent[0]
    text = _flex_text(flex)
    assert "包裝辨識到" in text
    assert "非官方驗證" in text
    assert "日本官方" not in text
    assert "官方認證" not in text


def test_c13_source_verified_foreign_classification_can_display():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "🟡", "conclusion_text": "測試結論",
        "product_identified": True, "product_name": "測試產品", "brand_name": "測試品牌",
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "foreign_product_evidence": {
            "jurisdiction": "JP",
            "classification": "指定医薬部外品",
            "source_type": "manufacturer_disclosure",
            "source_url": "https://example-trusted-source.test/product",
            "verification_status": "source_verified",
        },
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "海外資料分類" in text
    assert "指定医薬部外品" in text


def test_c14_foreign_classification_not_equal_taiwan_permit():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "🟡", "conclusion_text": "測試結論",
        "product_identified": True, "product_name": "測試產品", "brand_name": "測試品牌",
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "foreign_product_evidence": {
            "jurisdiction": "JP",
            "classification": "指定医薬部外品",
            "source_type": "manufacturer_disclosure",
            "source_url": "https://example-trusted-source.test/product",
            "verification_status": "source_verified",
        },
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "不等於台灣健康食品許可" in text


def test_c15_missing_source_url_never_shows_source_verified():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "🟡", "conclusion_text": "測試結論",
        "product_identified": True, "product_name": "測試產品", "brand_name": "測試品牌",
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "foreign_product_evidence": {
            "jurisdiction": "JP",
            "classification": "指定医薬部外品",
            "source_type": "manufacturer_disclosure",
            "source_url": None,
            "verification_status": "source_verified",
        },
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "海外資料分類" not in text
    assert "包裝辨識到" in text


# ---------------------------------------------------------------------------
# D. Regression（測項 16-20）
# ---------------------------------------------------------------------------


def test_d16_fish_oil_red_yeast_assessed_interactions_one(monkeypatch):
    _create_recent_analysis(monkeypatch, ingredients=["Omega-3", "魚油"])
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"這個可以跟紅麴一起吃嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    _reply_capture(monkeypatch)
    _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question(
        "u1", "這個可以跟紅麴一起吃嗎？", "token", _FakeBackgroundTasks(), context
    )
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    assert len(interaction_contexts[-1].get("interaction_warnings") or []) == 1


def test_d17_usage_query_intent_regression():
    from intent_classifier import classify_intent
    assert classify_intent("這個怎麼吃") == "usage_query"
    assert main._is_multimodal_question_intent("usage_query") is True


def test_d18_ingredients_followup_regression(monkeypatch):
    _create_recent_analysis(monkeypatch, ingredients=["Omega-3", "魚油"])
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "有哪些成分", "token", _FakeBackgroundTasks(), context)
    assert "Omega-3" in reply_sent[0][1]


def test_d19_lutein_effect_source_dedupe_regression():
    from report_agent import _build_effect_source_note

    effects = [
        {"name": "保護眼睛", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "抗氧化", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
    ]
    note = _build_effect_source_note(effects)
    assert note.count("https://epaper.ntuh.gov.tw/health/201234.html") == 1


def test_d20_multimodal_two_image_collection_regression(monkeypatch):
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    assert sent[0][0] == "flex"
    assert sent[1][0] == "text"
