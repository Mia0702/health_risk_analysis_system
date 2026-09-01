"""Professor Release Round B.2.5 (second ticket) — Usage-first Question
Routing, Follow-up Context Consistency & Effect Source UX。

檔名沿用 test_professor_release_round_b26.py（不是 ticket 建議的 b25），
因為 test_professor_release_round_b25.py 已經是前一輪「Elliptical
Interaction Follow-up Closure」的測試檔案，這裡改用下一個未使用的編號，
避免覆蓋既有測試。

真實 LINE E2E 發現的問題（見 Section 0-1）：

A. 使用者傳完照片後問「這個怎麼吃」，intent classifier 正確判斷為
   usage_query，但 MULTIMODAL_FINALIZE_INTENTS 忘記把 usage_query 列進去，
   導致問題被當成一般補充說明存進 supplemental_texts（回覆「已加入您的
   補充說明」），按下「開始分析」後也答非所問。
B. 即使問題被正確記下，「開始分析」後的 primary response 仍是完整
   Product Verification 卡，使用者得自己在裡面找食用方式，不符合
   Answer-First 原則。
C. 多張照片各自的食用方式文字，舊版只取第一張圖片的值，其餘照片辨識到
   的更完整資訊（例如「隨餐或飯後」「搭配開水」「多食無益」）會被整段
   丟棄。
D. 「葉黃素有什麼作用」的資料來源區把同一個 URL 重複顯示三次。

不修改 Neo4j／Supabase schema、interaction_checker.py 核心 evidence／
severity／scoring、HAS_EFFECT production data、TFDA CSV、Golden Dataset、
URL target-scoped claims、Profile、Scam engine、Flex scaling；不建立新的
通用聊天 memory；不讓 LLM 自行推算 dosage；不為了測試通過而 hardcode
特定產品名稱到程式邏輯（測試 fixture 本身使用魚油／紅麴／葉黃素等範例
資料，但沒有任何 main.py／report_agent.py／multimodal_merge.py 程式碼
寫死這些字串）。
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
        "status": "not_found",
        "source": None,
        "product": None,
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


def _fake_question_semantic_extraction(monkeypatch, entities_by_question: dict | None = None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _image_pipeline_result(
    *, brand=None, product=None, usage=None, warnings=None, active_or_key_ingredients=None,
):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "營養標示 成分"},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product,
                "brand_name": brand,
                "usage": usage,
                "warnings": warnings or [],
                "active_or_key_ingredients": active_or_key_ingredients or [],
            },
            "entities": {"ingredients": active_or_key_ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _product_pipeline_result(
    *, product_name="配方時代85%高濃度頂級魚油", brand_name="配方時代",
    usage=None, warnings=None, active_ingredients=("Omega-3", "挪威高濃度魚油", "rTG魚油", "魚油"),
):
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": product_name},
        "tool_stage": {"tool_name": "text", "tool_result": {}, "analysis_text": product_name},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product_name,
                "brand_name": brand_name,
                "usage": usage,
                "warnings": warnings or [],
                "active_or_key_ingredients": list(active_ingredients),
            },
            "entities": {
                "ingredients": list(active_ingredients),
                "products": [product_name] if product_name else [],
                "brands": [brand_name] if brand_name else [],
            },
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _create_recent_fish_oil_analysis(monkeypatch, user_id="u1", **kwargs):
    _patch_retrieval(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    pipeline_result = _product_pipeline_result(**kwargs)
    main._push_pipeline_report_with_intent(user_id, pipeline_result, "product_query")
    assert user_id in main.RECENT_ANALYSIS_BY_OWNER
    return push_sent


# ---------------------------------------------------------------------------
# Tests — A. Collecting Usage
# ---------------------------------------------------------------------------


def test_a1_active_bundle_usage_question_gets_usage_query_intent():
    from intent_classifier import classify_intent
    assert classify_intent("這個怎麼吃") == "usage_query"


def test_a2_usage_query_calls_set_question(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    assert bundle["question_text"] == "這個怎麼吃"
    assert bundle["question_intent"] == "usage_query"


def test_a3_usage_query_does_not_go_to_supplemental_text(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    assert bundle["supplemental_texts"] == []


def test_a4_reply_contains_recorded_question(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    assert "已記下問題" in reply_sent[0][1]
    assert "這個怎麼吃" in reply_sent[0][1]


def test_a5_reply_does_not_say_supplemental_added(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    assert "已加入您的補充說明" not in reply_sent[0][1]


def test_a6_does_not_finalize_immediately(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代", product="魚油"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    assert pmb.get_active_bundle_for_owner("u1") is not None


def test_a7_start_analysis_answers_usage_first(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage="一天2顆", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())

    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    kind, alt, flex = push_sent[0]
    assert alt == "食用方式"
    assert "一天2顆" in _flex_text(flex)


# ---------------------------------------------------------------------------
# Tests — B. Usage Evidence
# ---------------------------------------------------------------------------


def _merge_two_usage(usage_a, usage_b):
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "配方時代", "product_name": "85%高濃度頂級魚油", "usage": usage_a},
        entities={}, raw_analysis_text="",
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "配方時代", "product_name": "85%高濃度頂級魚油", "usage": usage_b},
        entities={}, raw_analysis_text="",
    )
    return multimodal_merge.merge_bundle_items(bundle)


def test_b8_one_day_two_pills_not_rewritten_to_per_time():
    merged = _merge_two_usage("一天2顆", "")
    assert merged["usage"] == "一天2顆"
    assert "每次2顆" not in (merged["usage"] or "")


def test_b9_compatible_evidence_merges_dosage_and_timing():
    merged = _merge_two_usage("一天2顆", "建議隨餐或飯後搭配開水食用")
    assert "2顆" in merged["usage"]
    assert "隨餐或飯後" in merged["usage"]
    assert merged["usage_conflict"] is False


def test_b10_conflicting_usage_not_silently_chosen():
    merged = _merge_two_usage("一天2顆", "一天5顆")
    assert merged["usage_conflict"] is True
    assert merged["usage"] is None


def test_b11_fish_oil_example_contains_daily_two_pills():
    merged = _merge_two_usage(
        "一天2顆",
        "建議隨餐或飯後搭配開水食用，一般保養每日2顆，加強保養早晚各2顆，食用方法：每日飯後搭配開水食用，多食無益",
    )
    assert "2顆" in merged["usage"]


def test_b12_contains_with_meal_or_after_meal():
    merged = _merge_two_usage(
        "一天2顆",
        "建議隨餐或飯後搭配開水食用，一般保養每日2顆，加強保養早晚各2顆，食用方法：每日飯後搭配開水食用，多食無益",
    )
    assert "隨餐或飯後" in merged["usage"]


def test_b13_contains_with_water():
    merged = _merge_two_usage(
        "一天2顆",
        "建議隨餐或飯後搭配開水食用，一般保養每日2顆，加強保養早晚各2顆，食用方法：每日飯後搭配開水食用，多食無益",
    )
    assert "搭配開水" in merged["usage"]


def test_b14_contains_excess_not_beneficial():
    merged = _merge_two_usage(
        "一天2顆",
        "建議隨餐或飯後搭配開水食用，一般保養每日2顆，加強保養早晚各2顆，食用方法：每日飯後搭配開水食用，多食無益",
    )
    assert "多食無益" in merged["usage"]


def test_b15_no_usage_compact_insufficient_reply(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, usage=None)
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "這個怎麼吃", "token", _FakeBackgroundTasks(), context)
    assert "沒有辨識到清楚的食用方式" in reply_sent[0][1]
    assert "補拍" in reply_sent[0][1]


# ---------------------------------------------------------------------------
# Tests — C. Follow-up
# ---------------------------------------------------------------------------


def test_c16_analyzed_product_how_to_eat_answers_usage(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, usage="每日2顆，隨餐或飯後搭配開水食用，多食無益")
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "這個怎麼吃", "token", _FakeBackgroundTasks(), context)
    assert "每日2顆" in reply_sent[0][1]


def test_c17_how_many_pills_per_day_answers_directly(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, usage="每日2顆，隨餐或飯後搭配開水食用")
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "一天吃幾顆", "token", _FakeBackgroundTasks(), context)
    assert "每日2顆" in reply_sent[0][1]


def test_c18_warnings_followup_not_regress(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, warnings=["凝血功能異常者請先諮詢醫師"])
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "有要注意什麼", "token", _FakeBackgroundTasks(), context)
    assert "凝血功能異常者請先諮詢醫師" in reply_sent[0][1]


def test_c19_ingredients_followup_not_regress(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "有哪些成分", "token", _FakeBackgroundTasks(), context)
    assert "Omega-3" in reply_sent[0][1]


def test_c20_new_topic_lutein_does_not_reuse_fish_oil(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"葉黃素有什麼作用？": {"products": [], "brands": [], "ingredients": ["葉黃素"]}}
    )
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "葉黃素有什麼作用？", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert reply_sent == []


# ---------------------------------------------------------------------------
# Tests — D. Interaction Consistency
# ---------------------------------------------------------------------------


def _latest_interaction_context():
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    return interaction_contexts[-1] if interaction_contexts else None


def _run_elliptical_followup(monkeypatch, user_text, new_terms=("紅麴",)):
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {user_text: {"products": [], "brands": [], "ingredients": list(new_terms)}}
    )
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", user_text, "token", _FakeBackgroundTasks(), context)
    return handled, reply_sent, push_sent


def test_d21_that_this_with_red_yeast_ne_is_pair_query(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, _, push_sent = _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_d22_requested_pair_contains_new_target(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)

    captured = {}
    original_push = main._push_pipeline_report_with_intent

    def _capture(uid, pipeline_result, intent, **kw):
        captured["kr"] = (pipeline_result.get("knowledge_retrieval_stage") or {}).get("result")
        return original_push(uid, pipeline_result, intent, **kw)

    main._push_pipeline_report_with_intent = _capture
    try:
        _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    finally:
        main._push_pipeline_report_with_intent = original_push

    kr = captured.get("kr") or {}
    assert "紅麴" in (kr.get("requested_pair_items") or [])


def test_d23_assessed_interactions_equals_one(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    ctx = _latest_interaction_context()
    assert len(ctx.get("interaction_warnings") or []) == 1


def test_d24_evidence_subject_object_fish_oil_red_yeast(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    ctx = _latest_interaction_context()
    warning = (ctx.get("interaction_warnings") or [])[0]
    assert warning.get("subject") and warning.get("object")
    assert "紅麴" in (warning.get("subject"), warning.get("object"))


def test_d25_confirmed_user_items_remains_empty(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)

    captured = {}
    original_push = main._push_pipeline_report_with_intent

    def _capture(uid, pipeline_result, intent, **kw):
        captured["kr"] = (pipeline_result.get("knowledge_retrieval_stage") or {}).get("result")
        return original_push(uid, pipeline_result, intent, **kw)

    main._push_pipeline_report_with_intent = _capture
    try:
        _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    finally:
        main._push_pipeline_report_with_intent = original_push

    kr = captured.get("kr") or {}
    assert kr.get("confirmed_user_items") == []


def test_d26_explicit_question_same_evidence(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _run_elliptical_followup(monkeypatch, "這個可以跟紅麴一起吃嗎？")
    ctx = _latest_interaction_context()
    assert len(ctx.get("interaction_warnings") or []) == 1


def test_d27_explicit_negation_regression(monkeypatch):
    """明確否定語句（「我沒有吃紅麴，只吃魚油」）不屬於本輪 elliptical
    follow-up 範圍（沒有 pairing connector 用於「新項目」語境，交由既有
    text pipeline／interaction_context_classifier.py 既有的
    _NEGATION_PATTERN 處理，本輪未修改），這裡只驗證不會被本輪新增的
    elliptical 判斷誤攔截成一定要走 override。"""
    _create_recent_fish_oil_analysis(monkeypatch)
    # 沒有 Recent Analysis 情境下的一般否定句，走既有流程，不受本輪影響；
    # 這裡驗證 _classify_follow_up_question 對純否定语句不會誤判成
    # ingredients/usage/warnings 類別而攔截。
    assert main._classify_follow_up_question("我沒有吃紅麴，只吃魚油") is None


# ---------------------------------------------------------------------------
# Tests — E. Effect Source
# ---------------------------------------------------------------------------


def test_e28_same_source_url_x3_shown_once():
    from report_agent import _build_effect_source_note

    effects = [
        {"name": "保護眼睛", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "抗氧化", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "降低黃斑部病變風險", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
    ]
    note = _build_effect_source_note(effects)
    assert note.count("https://epaper.ntuh.gov.tw/health/201234.html") == 1


def test_e29_backend_retains_per_effect_provenance():
    from report_agent import _build_effect_source_note

    effects = [
        {"name": "保護眼睛", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "抗氧化", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
    ]
    note = _build_effect_source_note(effects)
    assert "保護眼睛" in note
    assert "抗氧化" in note


def test_e30_source_less_effects_do_not_inherit_ntuh_source():
    from report_agent import _build_effect_source_note, EFFECT_SOURCE_NOTE

    effects = [{"name": "一般保養", "source_url": None}]
    note = _build_effect_source_note(effects)
    assert note == EFFECT_SOURCE_NOTE
    assert "ntuh" not in note.lower()


def test_e31_no_invented_publisher():
    from report_agent import _build_effect_source_note

    effects = [{"name": "保護眼睛", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"}]
    note = _build_effect_source_note(effects)
    assert "臺大醫院" not in note
    assert "台大醫院" not in note


def test_e32_source_url_remains_usable():
    from report_agent import _build_effect_source_note

    url = "https://epaper.ntuh.gov.tw/health/201234.html"
    effects = [{"name": "保護眼睛", "source_url": url}]
    note = _build_effect_source_note(effects)
    assert url in note


# ---------------------------------------------------------------------------
# Tests — F. Message Economy
# ---------------------------------------------------------------------------


def test_f33_saved_usage_question_no_giant_product_verification(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage="一天2顆", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    assert len(push_sent) == 1
    kind, alt, flex = push_sent[0]
    assert alt != "產品查詢"
    text = _flex_text(flex)
    for forbidden in ("AI 分析摘要", "本次重點", "詳細產品資訊", "法規提醒"):
        assert forbidden not in text


def test_f34_primary_usage_response_compact(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage="一天2顆", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    _, _, flex = push_sent[0]
    visible_text_len = sum(len(s) for s in _all_strings(flex) if len(s) > 6)
    assert visible_text_len < 500


def test_f35_full_label_remains_available_on_demand(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage="一天2顆", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    _, _, flex = push_sent[0]
    text = _flex_text(flex)
    assert "查看完整標示" in text
    assert "action=view_full_label" in text


def test_f36_flex_scaling_remains_true(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage="一天2顆", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    _, _, flex = push_sent[0]

    def _all_text_nodes_scaled(node) -> bool:
        if isinstance(node, dict):
            if node.get("type") == "text" and node.get("scaling") is not True:
                return False
            return all(_all_text_nodes_scaled(v) for v in node.values())
        if isinstance(node, (list, tuple)):
            return all(_all_text_nodes_scaled(v) for v in node)
        return True

    assert _all_text_nodes_scaled(flex) is True
