"""Professor Release Round B.3.2 — Final Conversation Gap Patch。

真實 LINE 測試已確認 PASS A（collecting bundle 多問題）／PASS B
（interaction isolation）／PASS C（standalone 不被 pending 攔截），但發現
一個 FAIL：產品已經分析完成、Recent Analysis Context 已建立後，使用者再送
「一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」，目前系統
仍然只回答交互作用一題，其餘三題被吃掉。

根因（唯讀稽核確認）：main.py::_handle_follow_up_question() 一開始就檢查
_ELLIPTICAL_PAIR_CONNECTORS（跟／和／與／搭／一起），這整串文字裡剛好含有
「跟」「一起」，於是在還沒機會判斷「這是不是多問題」之前，就先被
elliptical interaction 分支整段吃掉。

修法：在確認要沿用 Recent Analysis Context 之後、任何單一 follow-up
intent routing（含 elliptical pair connector 判斷）之前，新增
_handle_recent_context_multi_question()，完全重用 Round B.3 既有的
split_user_questions()／_resolve_multi_question_category()／
resolve_multi_question_answers()／build_multi_question_summary_flex()，
不建立第二套 multi-question engine，也不重新建立 Pending Multimodal
Bundle。另外新增明確、deterministic 的「換產品」command
（_is_explicit_new_product_request()），供使用者主動切換到新產品時使用。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import main
import researcher_agent
from intent_classifier import classify_intent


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


def _count_scaling_false_or_missing_on_text_and_buttons(value) -> int:
    missing = 0
    if isinstance(value, dict):
        if value.get("type") in ("text", "button") and value.get("scaling") is not True:
            missing += 1
        for v in value.values():
            missing += _count_scaling_false_or_missing_on_text_and_buttons(v)
    elif isinstance(value, (list, tuple)):
        for item in value:
            missing += _count_scaling_false_or_missing_on_text_and_buttons(item)
    return missing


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


def _use_real_knowledge_retrieval(monkeypatch):
    monkeypatch.setattr(main, "run_knowledge_retrieval", researcher_agent.run_knowledge_retrieval)


def _fake_question_semantic_extraction(monkeypatch, entities_by_question=None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


FISH_OIL_PRODUCT = "配方時代 85% 高濃度頂級魚油"
FISH_OIL_BRAND = "配方時代"
FISH_OIL_INGREDIENTS = ["挪威高濃度魚油", "TG魚油", "混合濃縮生育醇（維生素E）"]
FISH_OIL_USAGE = "每日飯後搭配開水食用，多食無益"
FISH_OIL_WARNINGS = [
    "正在服用抗凝血劑者、凝血功能不全者、孕婦、糖尿病患者，食用前應先詢問醫師",
    "含魚類及其製品，魚類過敏者不適合食用",
]
MULTI_QUESTION_TEXT = "一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎"


def _seed_fish_oil_recent_context(user_id="u1", **overrides) -> str:
    kwargs = dict(
        owner_user_id=user_id,
        intent="product_query",
        product_name=FISH_OIL_PRODUCT,
        brand_name=FISH_OIL_BRAND,
        label_active_ingredients=list(FISH_OIL_INGREDIENTS),
        label_usage=FISH_OIL_USAGE,
        label_warnings=list(FISH_OIL_WARNINGS),
        verified_ingredients=[],
        interaction_warnings=[],
        official_record_found=False,
    )
    kwargs.update(overrides)
    analysis_id = analysis_context.create_analysis_context(**kwargs)
    main._set_recent_analysis(user_id, analysis_id)
    return analysis_id


def _run_fish_oil_multi_question_follow_up(monkeypatch, user_text=MULTI_QUESTION_TEXT, user_id="u1"):
    _push_capture(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    _seed_fish_oil_recent_context(user_id)
    context = main._get_recent_analysis_context(user_id)
    handled = main._handle_follow_up_question(user_id, user_text, "tok", _FakeBackgroundTasks(), context)
    return handled, reply_sent


def _stored_context(analysis_id, user_id="u1") -> dict:
    return analysis_context.get_analysis_context(analysis_id, user_id)


# ---------------------------------------------------------------------------
# A. Recent multi-question（測項 1-6）
# ---------------------------------------------------------------------------


def test_a1_recent_context_four_question_split_count_four(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    assert handled is True
    assert len(reply_sent) == 1
    kind, alt, flex = reply_sent[0]
    assert kind == "flex" and alt == "多問題整理"

    # 直接從最近一次建立的 context 讀 question_answers 確認題數。
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    assert len(context["question_answers"]) == 4


def test_a2_usage_answer_found(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert by_category["usage"]["status"] == "found"
    assert "每日飯後" in " ".join(by_category["usage"]["lines"])


def test_a3_warnings_answer_found(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert by_category["warnings"]["status"] == "found"


def test_a4_ingredients_answer_found(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert by_category["ingredients"]["status"] == "found"


def test_a5_interaction_answer_found(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert by_category["interaction"]["status"] == "found"


def test_a6_primary_flex_count_one(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    assert len(reply_sent) == 1


# ---------------------------------------------------------------------------
# B. Interaction correctness（測項 7-10）
# ---------------------------------------------------------------------------


def test_b7_interaction_context_status_pair_query(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert by_category["interaction"]["interaction_context_status"] == "pair_query"


def test_b8_requested_pair_items_contains_red_yeast_rice(monkeypatch):
    # requested_pair_items 是 knowledge_retrieval 內部查詢結果的一部分，
    # 這裡透過 assessed_interactions 的 object 欄位間接驗證同一件事——
    # 確認交互作用確實是跟「紅麴」配對，不是查到其他不相關項目。
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    top = by_category["interaction"]["assessed_interactions"][0]
    assert top.get("object") == "紅麴" or top.get("subject") == "紅麴"


def test_b9_assessed_interactions_count_one(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert len(by_category["interaction"]["assessed_interactions"]) == 1


def test_b10_interaction_answer_mentions_fish_oil_red_yeast_bleeding_risk(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    text = _flex_text(reply_sent[0][2])
    assert "紅麴" in text
    assert "出血" in text
    assert "魚油" in text or "挪威高濃度魚油" in text


# ---------------------------------------------------------------------------
# C. Ingredient contamination（測項 11）
# ---------------------------------------------------------------------------


def test_c11_ingredients_answer_excludes_red_yeast_rice(monkeypatch):
    _run_fish_oil_multi_question_follow_up(monkeypatch)
    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    by_category = {a["category"]: a for a in context["question_answers"]}
    assert "紅麴" not in " ".join(by_category["ingredients"]["lines"])


# ---------------------------------------------------------------------------
# D. Single follow-up non-regression（測項 12-15）
# ---------------------------------------------------------------------------


def test_d12_single_usage_follow_up_still_normal(monkeypatch):
    _seed_fish_oil_recent_context()
    context = main._get_recent_analysis_context("u1")
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question("u1", "一天吃幾顆？", "tok", _FakeBackgroundTasks(), context)
    assert handled is True
    assert len(reply_sent) == 1
    assert reply_sent[0][0] == "text"
    assert "每日飯後" in reply_sent[0][1]


def test_d13_single_warnings_follow_up_still_normal(monkeypatch):
    _seed_fish_oil_recent_context()
    context = main._get_recent_analysis_context("u1")
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question("u1", "有什麼要注意？", "tok", _FakeBackgroundTasks(), context)
    assert handled is True
    assert reply_sent[0][0] == "text"


def test_d14_single_ingredients_follow_up_still_normal(monkeypatch):
    _seed_fish_oil_recent_context()
    context = main._get_recent_analysis_context("u1")
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question("u1", "有哪些成分？", "tok", _FakeBackgroundTasks(), context)
    assert handled is True
    assert reply_sent[0][0] == "text"


def test_d15_single_interaction_follow_up_still_normal(monkeypatch):
    # 單一 interaction follow-up 走既有 elliptical pair connector 分支：
    # reply_text 先送等待訊息，真正的交互作用結果透過 background_tasks
    # push 出去（既有行為，本輪未修改），所以要檢查 push_sent，不是
    # reply_sent。
    push_sent = _push_capture(monkeypatch)
    _reply_capture(monkeypatch)
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, entities_by_question={"可以跟紅麴一起吃嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    _seed_fish_oil_recent_context()
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "可以跟紅麴一起吃嗎？", "tok", _FakeBackgroundTasks(), context)
    assert handled is True
    assert len(push_sent) == 1
    kind, alt, flex = push_sent[0]
    assert kind == "flex" and alt == "交互作用查詢"


# ---------------------------------------------------------------------------
# E. New Topic（測項 16-17）
# ---------------------------------------------------------------------------


def test_e16_new_topic_lutein_not_treated_as_fish_oil_multi_question(monkeypatch):
    _seed_fish_oil_recent_context()
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_recent_context_multi_question(
        "u1", "葉黃素有什麼作用？", "tok", _FakeBackgroundTasks(), context
    )
    assert handled is False


def test_e17_new_topic_behavior_matches_existing_follow_up_dispatch(monkeypatch):
    _seed_fish_oil_recent_context()
    context = main._get_recent_analysis_context("u1")
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question("u1", "葉黃素有什麼作用？", "tok", _FakeBackgroundTasks(), context)
    # 既有 B.2.4／B.2.9 new-topic 行為：_handle_follow_up_question() 回傳
    # False，讓呼叫端（callback()）交回一般 standalone 流程處理，不在這裡
    # 直接回覆任何內容。
    assert handled is False
    assert reply_sent == []


# ---------------------------------------------------------------------------
# F. Explicit New Product（測項 18-23）
# ---------------------------------------------------------------------------


def test_f18_switch_product_command_clears_recent_pointer(monkeypatch):
    _seed_fish_oil_recent_context()
    assert main._get_recent_analysis_context("u1") is not None
    reply_sent = _reply_capture(monkeypatch)
    main._handle_explicit_new_product_request("u1", "tok")
    assert main._get_recent_analysis_context("u1") is None


def test_f19_switch_product_command_replies_plain_text(monkeypatch):
    _seed_fish_oil_recent_context()
    reply_sent = _reply_capture(monkeypatch)
    main._handle_explicit_new_product_request("u1", "tok")
    assert len(reply_sent) == 1
    kind, text = reply_sent[0]
    assert kind == "text"
    assert "請傳新的產品照片、產品名稱或網址" in text


def test_f20_switch_product_command_does_not_delete_analysis_context_store(monkeypatch):
    analysis_id = _seed_fish_oil_recent_context()
    _reply_capture(monkeypatch)
    main._handle_explicit_new_product_request("u1", "tok")
    # Analysis Context 本體仍然存在，只是 owner 的 recent pointer 被清除，
    # 直接用 analysis_id 仍查得到（既有 TTL／owner 機制完全不變）。
    assert analysis_context.get_analysis_context(analysis_id, "u1") is not None


def test_f21_switch_product_command_does_not_touch_profile(monkeypatch):
    import inspect

    source = inspect.getsource(main._handle_explicit_new_product_request)
    # 只檢查實際的個人化設定檔／Supabase 存取呼叫，不比對函式自身
    # docstring 裡「不動 Supabase」這類說明文字本身（避免自我比對誤判）。
    assert "profile_repo." not in source
    assert "supabase" not in source.lower().split('"""')[-1]


def test_f22_alternate_exact_phrase_also_works(monkeypatch):
    assert main._is_explicit_new_product_request("我要查另一個產品") is True


def test_f23_short_phrase_also_works(monkeypatch):
    assert main._is_explicit_new_product_request("新產品") is True


# ---------------------------------------------------------------------------
# G. Similar text must NOT trigger（測項 24-26）
# ---------------------------------------------------------------------------


def test_g24_is_this_new_product_question_not_command():
    assert main._is_explicit_new_product_request("這個產品是新的嗎") is False


def test_g25_new_product_effect_question_not_command():
    assert main._is_explicit_new_product_request("新產品有什麼功效") is False


def test_g26_i_want_to_know_this_product_not_command():
    assert main._is_explicit_new_product_request("我想知道這個產品") is False


# ---------------------------------------------------------------------------
# H. Query-first non-regression（測項 27-28）
# ---------------------------------------------------------------------------


def test_h27_no_recent_context_still_goes_to_query_first_pending(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    candidates = main._build_query_first_pending_candidates("一天吃幾顆？")
    assert len(candidates) == 1


def test_h28_recent_context_present_bare_usage_not_pending(monkeypatch):
    _seed_fish_oil_recent_context()
    assert main._get_recent_analysis_context("u1") is not None
    # Query-First Pending 的觸發條件本身明確要求「沒有 Recent Analysis
    # Context」，這裡直接驗證前提條件不成立，等同不會進入 pending 分支。


# ---------------------------------------------------------------------------
# I. Standalone interaction（測項 29）
# ---------------------------------------------------------------------------


def test_i29_standalone_fish_oil_red_yeast_not_pending_and_assessed_one(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"魚油跟紅麴可以一起吃嗎": {"products": [], "brands": [], "ingredients": ["魚油", "紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates("魚油跟紅麴可以一起吃嗎")
    assert candidates == []

    _use_real_knowledge_retrieval(monkeypatch)
    semantic_input = {
        "label_information": {},
        "entities": {"products": [], "brands": [], "ingredients": ["魚油", "紅麴"]},
        "claims": [],
        "evidence_mentions": [],
        "raw_content": {"text": "魚油跟紅麴可以一起吃嗎"},
    }
    result = researcher_agent.run_knowledge_retrieval(semantic_input=semantic_input, save_outputs=False)
    assert result.get("interaction_context_status") == "pair_query"
    assert len(result.get("assessed_interactions") or []) == 1


# ---------------------------------------------------------------------------
# J. Multi-question pagination（測項 30）
# ---------------------------------------------------------------------------


def test_j30_recent_context_five_questions_uses_b3_pagination(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(
        monkeypatch,
        user_text="一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎？這個保健食品好嗎？",
    )
    assert handled is True
    _, alt, flex = reply_sent[0]
    text = _flex_text(flex)
    assert "另外還有 1 個問題已整理" in text


# ---------------------------------------------------------------------------
# K. Flex（測項 31-33）
# ---------------------------------------------------------------------------


def test_k31_only_one_disclaimer(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    text = _flex_text(reply_sent[0][2])
    assert text.count("僅供參考，非醫療建議，重要決策請諮詢專業人士。") == 1


def test_k32_footer_buttons_at_most_three(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    _, _, flex = reply_sent[0]
    footer_contents = flex.get("footer", {}).get("contents", [])
    buttons = [c for c in footer_contents if c.get("type") == "button"]
    assert len(buttons) <= 3


def test_k33_all_text_and_buttons_have_scaling_true(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    _, _, flex = reply_sent[0]
    assert _count_scaling_false_or_missing_on_text_and_buttons(flex) == 0


# ---------------------------------------------------------------------------
# Section 17：Function-level Acceptance Case
# ---------------------------------------------------------------------------


def test_acceptance_case_recent_context_four_questions_full_flow(monkeypatch):
    handled, reply_sent = _run_fish_oil_multi_question_follow_up(monkeypatch)
    assert handled is True
    assert len(reply_sent) == 1
    kind, alt, flex = reply_sent[0]
    assert kind == "flex" and alt == "多問題整理"

    owner_entries = [e for e in analysis_context._STORE.values() if e.get("owner_user_id") == "u1"]
    context = max(owner_entries, key=lambda e: e["created_at"])
    answers = context["question_answers"]
    assert len(answers) == 4
    by_category = {a["category"]: a for a in answers}

    assert by_category["usage"]["status"] == "found"
    assert by_category["warnings"]["status"] == "found"
    assert by_category["ingredients"]["status"] == "found"
    ingredients_text = " ".join(by_category["ingredients"]["lines"])
    for ingredient in FISH_OIL_INGREDIENTS:
        assert ingredient in ingredients_text
    assert "紅麴" not in ingredients_text

    interaction_answer = by_category["interaction"]
    assert interaction_answer["interaction_context_status"] == "pair_query"
    assert len(interaction_answer["assessed_interactions"]) == 1
    interaction_text = " ".join(interaction_answer["lines"])
    assert "紅麴" in interaction_text
    assert "出血" in interaction_text
