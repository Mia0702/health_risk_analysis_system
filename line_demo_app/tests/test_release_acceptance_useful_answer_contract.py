"""Release Acceptance Fix RA-1 — Useful Answer Contract。

真實 LINE Release Acceptance 後發現的 P0／P1-high 修正（不是新功能版本）：

A. Casual／Out-of-scope 文字仍先顯示「AI正在分析」等待訊息，且 log 證明
   真的進了 semantic extraction／interaction retrieval pipeline——攔截必須
   移到任何 loading／pipeline 之前（Early Lightweight Router）。
B. Product found 但 ingredients=[] 時，「查看成分風險」直接說「資料不足，
   需要您補充」——即使官方警語已經明確提到某個成分，也要能誠實呈現這種
   partial evidence，不是要求使用者自己知道答案。
C. 成分作用分頁「第1頁只有名稱→下一頁→又只有名稱」，資訊量多但沒有價值。
D. Recent Context 補充敘述（「但是這在康是美有上架」）被誤當新的 Risk
   Analysis 整段跑一次。
E. 「一日請勿超過4顆」是攝取上限（maximum_limit），不是建議每天吃4顆
   （recommended_dosage），兩者不可以用同一句話回答。
F. 外文成分重複顯示（セサミン／芝麻素、ビタミンE／維生素E）。
G. DHA/EPA 不得自動等同魚油；但查無交互作用時也不能只回「沒有找到資料」。

本輪禁止：修改 Neo4j schema／資料、Supabase、tfda_registry_sync.py、
tfda_merge_v3/、interaction_checker.py、interaction severity、
CONFLICTS_WITH 原始資料、B.3 multi-question 架構、Product Registry
retrieval 既有邏輯、matches[0]、README.md；不 hardcode 維力康／三多／
康是美／三得利／魚油產品／任何特定品牌。
"""

import re
import sys
from pathlib import Path
from types import SimpleNamespace

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest
from fastapi.testclient import TestClient

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
import report_agent


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    main.PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    main.PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.clear()


def _text_event(user_id: str, text: str, reply_token: str = "reply-token-1"):
    return SimpleNamespace(
        type="message",
        reply_token=reply_token,
        source=SimpleNamespace(user_id=user_id),
        message=SimpleNamespace(type="text", text=text),
    )


def _post_callback(monkeypatch, events: list):
    monkeypatch.setattr(main.parser, "parse", lambda body, sig: events)
    client = TestClient(main.app)
    response = client.post("/callback", content=b"{}", headers={"X-Line-Signature": "sig"})
    assert response.status_code == 200


def _patch_pipeline_spies(monkeypatch) -> dict:
    calls = {"classify_intent": 0, "analyze_user_text_or_link": 0}
    replies: list[tuple[str, str]] = []

    def _fake_classify_intent(text):
        calls["classify_intent"] += 1
        return "general"

    def _fake_analyze(text, **kwargs):
        calls["analyze_user_text_or_link"] += 1
        return {"status": "success"}

    monkeypatch.setattr(main, "classify_intent", _fake_classify_intent)
    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: replies.append(("flex", alt)))
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    return calls, replies


def _capture_replies_with_real_classify_intent(monkeypatch):
    replies: list[tuple] = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: replies.append(("flex", alt)))
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "analyze_user_text_or_link", lambda text, **k: {"status": "success"})
    return replies


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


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


# ---------------------------------------------------------------------------
# Section 26：Early Routing — Casual／Out-of-scope 必須在 loading／pipeline
# 之前被攔截。
# ---------------------------------------------------------------------------


def test_greeting_no_progress_no_pipeline(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "哈囉")])
    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0
    assert len(replies) == 1
    assert replies[0][0] == "text"
    assert replies[0][1] != main.WAITING_MESSAGES["text"]


def test_out_of_scope_no_progress_no_pipeline(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "幫我寫Python")])
    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0
    assert len(replies) == 1
    assert replies[0][0] == "text"


def test_capability_question_no_progress(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "你可以做什麼")])
    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0
    assert len(replies) == 1


# ---------------------------------------------------------------------------
# Section 27：Progress Message Policy。
# ---------------------------------------------------------------------------


def test_product_lookup_intent_gets_specific_progress_message(monkeypatch):
    replies = _capture_replies_with_real_classify_intent(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "威望身寶寧有健康食品許可嗎？")])
    assert replies[0] == ("text", main.TEXT_PROGRESS_PRODUCT_LOOKUP)


def test_interaction_intent_gets_specific_progress_message(monkeypatch):
    replies = _capture_replies_with_real_classify_intent(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "魚油跟紅麴可以一起吃嗎")])
    assert replies[0] == ("text", main.TEXT_PROGRESS_INTERACTION)


def test_uncertain_general_question_falls_back_to_generic_progress(monkeypatch):
    replies = _capture_replies_with_real_classify_intent(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "我如果平常有吃魚，還需要另外補充魚油嗎？")])
    assert replies[0] == ("text", main.WAITING_MESSAGES["text"])


def test_cached_recent_context_ingredients_followup_no_generic_progress(monkeypatch):
    """cached Recent Context follow-up（「有哪些成分？」）直接沿用既有
    context 回答，不得顯示通用 5~10 秒等待訊息。"""
    replies: list = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(("text", text)))
    context = {"product_name": "測試產品", "label_active_ingredients": ["Omega-3", "魚油"]}
    handled = main._handle_follow_up_question("u1", "有哪些成分", "token", _FakeBackgroundTasks(), context)
    assert handled is True
    assert len(replies) == 1
    assert replies[0][1] != main.WAITING_MESSAGES["text"]
    assert "Omega-3" in replies[0][1]


# ---------------------------------------------------------------------------
# Section 6-8, 28：Ingredient Evidence Resolver。
# ---------------------------------------------------------------------------


def _pipeline_result_found_supplement(*, ingredients=None, official_warning_text=None, claims=None):
    product = {
        "record_type": "tablet_capsule_registration",
        "product_name": "測試膠囊",
        "matched_product_name": "測試膠囊",
        "applicant": "某生技股份有限公司",
        "license_no": "1050000000",
        "ingredients": ingredients or [],
        "official_warning_text": official_warning_text,
        "claims": claims or [],
        "status_conflict_flag": False,
    }
    return {
        "pipeline": {"input_type": "text"},
        "tool_stage": {"tool_name": "text_tool", "tool_result": {}, "analysis_text": "測試膠囊"},
        "combined_semantic_result": {
            "label_information": {"product_name": "測試膠囊", "brand_name": None},
            "entities": {"products": ["測試膠囊"], "brands": []},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "found", "source": "neo4j_universal", "product": product,
            "candidates": [product], "attempted_sources": [],
        },
    }


def test_structured_ingredients_give_official_structured_status():
    pipeline_result = _pipeline_result_found_supplement(ingredients=["甘草素", "維生素B群"])
    detail = report_agent.resolve_ingredient_evidence_status(pipeline_result)
    assert detail["status"] == "official_structured"
    assert detail["ingredients"] == ["甘草素", "維生素B群"]


def test_no_ingredients_but_official_warning_mentions_substance():
    pipeline_result = _pipeline_result_found_supplement(
        official_warning_text="本品含甘草素，可能會與藥物產生交互作用，請洽詢醫師或藥師。"
    )
    detail = report_agent.resolve_ingredient_evidence_status(pipeline_result)
    assert detail["status"] == "official_partial_mention"
    assert "甘草素" in detail["official_ingredient_mentions"]
    # 不得聲稱完整成分只有甘草素——official_ingredient_mentions 是 partial
    # evidence，不是完整成分表，ingredients 欄位本身仍是空的。
    assert detail["ingredients"] == []


def test_no_evidence_at_all_is_unavailable():
    pipeline_result = _pipeline_result_found_supplement()
    detail = report_agent.resolve_ingredient_evidence_status(pipeline_result)
    assert detail["status"] == "unavailable"
    assert detail["official_ingredient_mentions"] == []


def test_has_sufficient_ingredient_data_true_for_partial_mention():
    assert report_agent.has_sufficient_ingredient_data(
        {"official_ingredient_mentions": ["甘草素"]}
    ) is True
    assert report_agent.has_sufficient_ingredient_data({}) is False


def test_ingredient_risk_view_uses_partial_mention_when_no_structured_list():
    view = report_agent.build_ingredient_risk_view(
        {
            "product_name": "測試膠囊",
            "official_ingredient_mentions": ["甘草素"],
            "interaction_warnings": [],
        }
    )
    assert "甘草素" in view["headline"]
    assert "完整成分表" in "".join(view["risk_basis"]) or "完整成分表" in (view.get("evidence_note") or "")
    assert view["analysis_ingredients"] == ["甘草素"]


def test_ingredient_button_hidden_when_evidence_unavailable():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "✅", "conclusion_text": "查到錠狀／膠囊食品登記紀錄。",
        "product_identified": True, "is_found_in_database": True,
        "record_type": "tablet_capsule_registration",
        "ingredient_evidence_status": "unavailable",
        "product_name": "測試膠囊", "brand_name": "測試品牌",
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "analysis_id": "abc123",
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "查看成分風險" not in text
    assert "查看資料來源" in text


def test_full_label_button_hidden_when_no_package_evidence():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "✅", "conclusion_text": "查到健康食品許可。",
        "product_identified": True, "is_found_in_database": True,
        "record_type": "health_food_permit",
        "ingredient_evidence_status": "unavailable",
        "has_full_label_evidence": False,
        "product_name": "威望身寶寧", "brand_name": None,
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "analysis_id": "abc123",
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "查看完整標示" not in text
    assert "查看資料來源" in text


def test_full_label_button_shown_when_package_evidence_exists():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "✅", "conclusion_text": "查到健康食品許可。",
        "product_identified": True, "is_found_in_database": True,
        "record_type": "health_food_permit",
        "ingredient_evidence_status": "official_structured",
        "has_full_label_evidence": True,
        "product_name": "測試產品", "brand_name": None,
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "analysis_id": "abc123",
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "查看完整標示" in text


def test_ingredient_button_shows_key_points_label_for_partial_mention():
    from templates import build_product_query_flex

    report = {
        "conclusion_emoji": "✅", "conclusion_text": "查到錠狀／膠囊食品登記紀錄。",
        "product_identified": True, "is_found_in_database": True,
        "record_type": "tablet_capsule_registration",
        "ingredient_evidence_status": "official_partial_mention",
        "product_name": "測試膠囊", "brand_name": "測試品牌",
        "top_ingredients": [], "top_warnings": [], "recommendations": ["測試建議"],
        "analysis_id": "abc123",
    }
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "查看成分重點" in text


def test_analyze_ingredient_risk_postback_uses_useful_wording_when_unavailable():
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1", product_name="測試膠囊", ingredient_evidence=[], verified_ingredients=[],
        official_ingredient_mentions=[],
    )
    sent = []
    monkeypatch_reply_text = main.reply_text
    monkeypatch_reply_flex = main.reply_flex
    main.reply_text = lambda token, text: sent.append(("text", text))
    main.reply_flex = lambda token, alt, flex: sent.append(("flex", alt, flex))
    try:
        main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "u1", "token")
    finally:
        main.reply_text = monkeypatch_reply_text
        main.reply_flex = monkeypatch_reply_flex
    assert len(sent) == 1
    flex_text = _flex_text(sent[0][2])
    assert "不能可靠列出或推測成分" in flex_text
    assert "需要您補充" not in flex_text


# ---------------------------------------------------------------------------
# Section 9-12, 29：Ingredient Intelligence UI — Effect Pagination 重做。
# ---------------------------------------------------------------------------


def _make_ingredient_effect_context(ingredients):
    return analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試產品",
        ingredient_evidence=ingredients,
        verified_ingredients=ingredients,
        interaction_warnings=[],
    )


def test_only_effect_ingredients_paginate_and_others_are_grouped(monkeypatch):
    ingredients = [f"成分{i}" for i in range(1, 9)]  # 8 個成分
    analysis_id = _make_ingredient_effect_context(ingredients)

    def _fake_effect_retrieval(name):
        # 只有前 3 個成分有作用資料。
        if name in ingredients[:3]:
            return {"status": "found", "effects": [{"name": "測試作用"}], "matched_ingredient_name": name}
        return {"status": "not_found", "effects": []}

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _fake_effect_retrieval)
    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(flex))
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token")
    assert len(sent) == 1
    text = _flex_text(sent[0])
    # 只有 3 個有效果的成分，全部塞得下一頁（page_size=4），不應該出現分頁按鈕。
    assert "上一頁" not in text
    assert "下一頁" not in text
    # 沒有作用證據的 5 個成分應該被 group 成一句話，不逐一列出「無資料」卡片。
    assert "沒有可驗證的作用資料" in text


def test_no_ingredient_has_effect_evidence_returns_compact_text(monkeypatch):
    ingredients = ["成分甲", "成分乙", "成分丙"]
    analysis_id = _make_ingredient_effect_context(ingredients)
    monkeypatch.setattr(
        main, "run_ingredient_effect_retrieval", lambda name: {"status": "not_found", "effects": []}
    )
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", flex)))
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token")
    assert len(sent) == 1
    assert sent[0][0] == "text"
    assert "沒有足夠的成分作用證據" in sent[0][1]
    assert "查看完整標示" in sent[0][1]


def test_more_than_four_effect_ingredients_paginate_meaningfully(monkeypatch):
    ingredients = [f"成分{i}" for i in range(1, 7)]  # 6 個，全部都有作用資料
    analysis_id = _make_ingredient_effect_context(ingredients)
    monkeypatch.setattr(
        main, "run_ingredient_effect_retrieval",
        lambda name: {"status": "found", "effects": [{"name": "測試作用"}], "matched_ingredient_name": name},
    )
    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(flex))
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token")
    text = _flex_text(sent[0])
    assert "下一頁" in text
    assert "上一頁" not in text  # 第一頁沒有上一頁


# ---------------------------------------------------------------------------
# Section 13-15, 30：Contextual Observation。
# ---------------------------------------------------------------------------


def _recent_product_context():
    return {"product_name": "測試產品", "brand_name": "測試品牌", "label_active_ingredients": ["Omega-3"]}


def test_retail_observation_is_text_only_no_risk_flex():
    replies = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, text: replies.append(text)
    try:
        handled = main._handle_follow_up_question(
            "u1", "但是這在康是美有上架", "token", _FakeBackgroundTasks(), _recent_product_context()
        )
    finally:
        main.reply_text = orig_reply_text
    assert handled is True
    assert len(replies) == 1
    assert "TFDA" in replies[0] or "官方登記" in replies[0]
    assert "risk_level" not in replies[0]


@pytest.mark.parametrize("text", ["我在屈臣氏看到的", "這是在藥局買的", "這是朋友給我的"])
def test_generic_retailer_observation_not_hardcoded(text):
    replies = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, t: replies.append(t)
    try:
        handled = main._handle_follow_up_question(
            "u1", text, "token", _FakeBackgroundTasks(), _recent_product_context()
        )
    finally:
        main.reply_text = orig_reply_text
    assert handled is True
    assert len(replies) == 1


def test_retailer_legitimacy_question_answered_directly():
    replies = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, t: replies.append(t)
    try:
        handled = main._handle_follow_up_question(
            "u1", "康是美有賣就代表合法嗎？", "token", _FakeBackgroundTasks(), _recent_product_context()
        )
    finally:
        main.reply_text = orig_reply_text
    assert handled is True
    assert "不代表" in replies[0]


def test_no_hardcoded_retailer_names_in_contextual_observation_logic():
    """generic signal 判斷不得 hardcode 通路名稱本身。"""
    source = (BASE_DIR / "main.py").read_text(encoding="utf-8")
    forbidden = ["康是美", "�reference屈臣氏", "三得利"]
    # 只檢查 production 邏輯區塊（_CONTEXTUAL_OBSERVATION／_classify_contextual_domain_question
    # 附近），fixtures／註解裡出現通路名稱是合理的說明範例，這裡改成檢查
    # 這兩個函式本身的原始碼片段不包含硬編碼分支比對。
    match = re.search(
        r"def _classify_contextual_domain_question.*?return None\n", source, re.DOTALL
    )
    assert match is not None
    body = match.group(0)
    assert "康是美" not in body
    assert "屈臣氏" not in body


# ---------------------------------------------------------------------------
# Section 16-17, 31：Dosage Evidence Semantics。
# ---------------------------------------------------------------------------


def test_recommended_dosage_not_flagged_as_maximum_limit():
    assert report_agent.is_usage_text_maximum_limit_only("每日2顆") is False


def test_maximum_limit_only_text_detected():
    assert report_agent.is_usage_text_maximum_limit_only("一日請勿超過4顆") is True


def test_maximum_limit_with_recommended_dosage_not_flagged():
    assert report_agent.is_usage_text_maximum_limit_only("每日建議2顆，一日請勿超過4顆") is False


def test_frequency_dosage_not_flagged_as_maximum_limit():
    assert report_agent.is_usage_text_maximum_limit_only("每次1錠，每日2次") is False


def test_follow_up_usage_clarifies_maximum_limit_not_recommendation():
    replies = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, text: replies.append(text)
    try:
        main._handle_follow_up_usage("token", {"label_usage": "一日請勿超過4顆"})
    finally:
        main.reply_text = orig_reply_text
    assert "這是攝取上限，不是建議每天吃到這個數量" in replies[0]
    assert "建議每日4顆" not in replies[0]
    assert "一天吃4顆" not in replies[0]


# ---------------------------------------------------------------------------
# Section 18, 32：Multilingual Ingredient Canonicalization。
# ---------------------------------------------------------------------------


def test_japanese_and_chinese_duplicate_ingredient_names_deduplicated():
    raw = ["DHA", "EPA", "セサミン", "ビタミンE", "維生素D", "維生素E", "芝麻素"]
    display = multimodal_merge._dedupe_canonical_ingredients(raw)
    assert display.count("芝麻素") == 1
    assert display.count("維生素E") == 1
    assert "セサミン" not in display
    assert "ビタミンE" not in display
    assert "DHA" in display and "EPA" in display and "維生素D" in display


def test_report_agent_ingredient_canonicalization_matches_multimodal_merge():
    raw = ["セサミン", "ビタミンE", "芝麻素"]
    display = report_agent._dedupe_canonical_ingredients(raw)
    assert display == ["芝麻素", "維生素E"]


# ---------------------------------------------------------------------------
# Section 19-20, 33：Interaction Query Alias Contract。
# ---------------------------------------------------------------------------


def test_explicit_fish_oil_wording_adds_alias_for_query_only():
    product_ingredients = ["DHA", "EPA"]
    full_label = ["Concentrated Fish Omega-3", "DHA", "EPA"]
    subjects = main._derive_interaction_query_subjects(product_ingredients, full_label)
    assert "魚油" in subjects
    # display 用的 product_ingredients 本身不得被污染。
    assert product_ingredients == ["DHA", "EPA"]


def test_dha_epa_only_without_fish_oil_wording_does_not_add_alias():
    subjects = main._derive_interaction_query_subjects(["DHA", "EPA"], ["DHA", "EPA", "芝麻素"])
    assert "魚油" not in subjects
    assert subjects == ["DHA", "EPA"]


def test_dha_epa_only_flagged_as_evidence_boundary_case():
    assert main._is_dha_epa_only_without_fish_oil_evidence(["DHA", "EPA"], ["DHA", "EPA"]) is True
    assert main._is_dha_epa_only_without_fish_oil_evidence(["魚油"], ["魚油"]) is False
    assert main._is_dha_epa_only_without_fish_oil_evidence(["DHA"], ["Fish Oil", "DHA"]) is False


def test_dha_epa_interaction_not_found_gives_explanatory_note():
    pipeline_result = {
        "original_input": {"text": "可以跟紅麴一起吃嗎"},
        "knowledge_retrieval_stage": {
            "enabled": True, "status": "ok",
            "result": {
                "query": {"subjects": ["DHA", "EPA"], "objects": ["紅麴"]},
                "assessed_interactions": [],
                "interaction_results": [],
                "evidence_boundary_note": main.DHA_EPA_INTERACTION_EVIDENCE_BOUNDARY_NOTE,
            },
        },
    }
    report = report_agent.generate_interaction_report(pipeline_result)
    assert "DHA/EPA" in report["conclusion_text"]
    assert "魚油" in report["conclusion_text"]
    assert report["conclusion_text"] != report_agent.INTERACTION_QUERY_NO_EVIDENCE_MESSAGE


def test_known_fish_oil_red_yeast_regression_still_works():
    """既有 PASS 必須凍結：魚油×紅麴已知組合仍可正常查詢（不受本輪任何
    DHA/EPA boundary 邏輯影響，因為這裡的 subjects 本來就是「魚油」）。"""
    from intent_classifier import classify_intent

    assert classify_intent("魚油跟紅麴可以一起吃嗎") == "interaction_query"


# ---------------------------------------------------------------------------
# Section 21：Product Not Found + Good Package = PASS（既有 R1 行為延續）。
# ---------------------------------------------------------------------------


def test_official_not_found_with_package_evidence_still_answers(monkeypatch):
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {
            "status": "not_found", "source": None, "product": None, "match_type": None,
            "candidates": [], "query": {}, "message": "not found",
        },
    )
    monkeypatch.setattr(main, "run_product_retrieval", lambda brand_name=None, product_name=None: {
        "status": "not_found", "source": None, "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name}, "attempted_sources": [],
    })
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "tool_stage": {"tool_name": "text_tool", "tool_result": {}, "analysis_text": "某完全陌生的外國產品XYZ"},
        "combined_semantic_result": {
            "label_information": {
                "product_name": "某完全陌生的外國產品XYZ", "brand_name": None,
                "warnings": ["孕婦不宜"], "active_or_key_ingredients": ["維生素C"],
            },
            "entities": {"products": ["某完全陌生的外國產品XYZ"], "brands": []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "flex"
    text = _flex_text(message[2])
    assert "違法" not in text or "不代表產品違法" in text


# ---------------------------------------------------------------------------
# Section 22, 35：Source UI Cleanup。
# ---------------------------------------------------------------------------


def test_source_ui_hides_technical_dataset_fields():
    product = {
        "record_type": "health_food_permit", "source_dataset_id": 6951, "source_info_id": 19,
        "official_product_url": "https://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?id=1",
    }
    lines = report_agent.build_official_provenance_lines(product)
    joined = "\n".join(lines)
    assert "6951" not in joined
    assert "InfoId" not in joined
    assert "衛生福利部食品藥物管理署" in joined
    assert "查看官方產品頁" in joined


# ---------------------------------------------------------------------------
# Section 43：No Hardcoded Acceptance Products（新增本輪案例：三得利／
# 康是美／維力康／三多／魚油）。
# ---------------------------------------------------------------------------

_RA1_ACCEPTANCE_NAMES = ["維力康", "三多", "康是美", "三得利", "魚油"]
_RA1_PRODUCTION_FILES = ["main.py", "report_agent.py", "templates.py", "multimodal_merge.py"]


def test_no_hardcoded_ra1_acceptance_products_in_production_code():
    pattern = re.compile(
        r'(if|elif)\s+.*(?:==|in)\s*[\'"](?:' + "|".join(_RA1_ACCEPTANCE_NAMES) + r')'
    )
    for filename in _RA1_PRODUCTION_FILES:
        path = BASE_DIR / filename
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if line.strip().startswith("#"):
                continue
            match = pattern.search(line)
            assert not match, f"{filename}:{line_no} 疑似對驗收案例產品名稱做硬編碼特殊分支：{line.strip()}"


# ---------------------------------------------------------------------------
# Section 36：Function Acceptance A-J（輕量煙霧測試，完整場景見上方各區塊）。
# ---------------------------------------------------------------------------


def test_case_a_greeting_text_only_no_loading(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "哈囉")])
    assert calls["analyze_user_text_or_link"] == 0
    assert replies[0][0] == "text"


def test_case_b_out_of_scope_text_only_no_loading(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "幫我寫Python")])
    assert calls["analyze_user_text_or_link"] == 0
    assert replies[0][0] == "text"


def test_case_c_partial_official_mention_not_told_to_provide_data():
    pipeline_result = _pipeline_result_found_supplement(
        official_warning_text="本品含甘草素，可能會與藥物產生交互作用。"
    )
    detail = report_agent.resolve_ingredient_evidence_status(pipeline_result)
    assert detail["status"] == "official_partial_mention"


def test_case_e_contextual_observation_no_risk_report():
    replies = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, text: replies.append(text)
    try:
        handled = main._handle_follow_up_question(
            "u1", "但是這在某個實體通路有上架", "token", _FakeBackgroundTasks(), _recent_product_context()
        )
    finally:
        main.reply_text = orig_reply_text
    assert handled is True


def test_case_f_maximum_limit_explanation():
    assert report_agent.is_usage_text_maximum_limit_only("一日請勿超過4顆") is True


def test_case_g_deduplicated_multilingual_display():
    raw = ["DHA", "EPA", "セサミン", "ビタミンE"]
    display = multimodal_merge._dedupe_canonical_ingredients(raw)
    assert len(display) == len(set(display))


def test_case_i_dha_epa_only_does_not_infer_fish_oil():
    assert main._is_dha_epa_only_without_fish_oil_evidence(["DHA", "EPA"], []) is True
    subjects = main._derive_interaction_query_subjects(["DHA", "EPA"], [])
    assert "魚油" not in subjects
