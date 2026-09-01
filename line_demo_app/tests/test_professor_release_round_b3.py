"""Professor Release Round B.3 — Multi-question Conversation Orchestration。

真實 LINE E2E 發現 P0 correctness bug：使用者針對剛上傳的魚油產品一次輸入
「一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」，語意萃取已經
正確理解四個不同問題，但 Controller／routing 只保留整句話的單一
classify_intent()（interaction_query），導致 usage／warnings／ingredients
三個子問題被吃掉，更嚴重的是整串未拆分文字送進 interaction 語意萃取，
assessed_interactions 掉回 0——即使系統確實收錄魚油×紅麴的交互作用資料。

本輪不修改 classify_intent()／intent taxonomy／interaction_checker.py／
Neo4j／Supabase／HAS_EFFECT／Product Retrieval 核心／Profile／Scam／URL
target-scoping／Rich Menu／Flex scaling，只新增 split_user_questions()
（Task B）、Pending Bundle 的 questions[]／append_question()（Task A／D）、
resolve_multi_question_answers()（Task F／G／H）、
build_multi_question_summary_flex()（Task I／J）。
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


def _count_scaling_false_or_missing_on_text_and_buttons(value) -> int:
    """遞迴計算 Flex 結構裡有幾個 text／button component 缺少
    scaling:true（Task F Section 12 要求全部 text/button 都要 scaling:true）。
    """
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
    """Task D（P0 correctness fix）驗證必須真的呼叫既有
    run_knowledge_retrieval()／interaction_checker.py（完全不修改，本輪
    只是不再把污染過的整串文字送進去），不能整個 mock 掉，否則證明不了
    routing／scoping 修好了。"""
    monkeypatch.setattr(main, "run_knowledge_retrieval", researcher_agent.run_knowledge_retrieval)


def _fake_question_semantic_extraction(monkeypatch, entities_by_question=None):
    """避免測試依賴真實 GPT 呼叫——只 mock 語意萃取本身（
    _extract_question_semantic_entities() 內部呼叫的
    analyze_user_text_or_link()），run_knowledge_retrieval()／
    interaction_checker.py 仍然是真的在跑，證明 isolation 修法本身正確。
    """
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _image_pipeline_result(*, brand=None, product=None, usage=None, warnings=None, ingredients=None, raw_text=""):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": raw_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product, "brand_name": brand, "usage": usage,
                "warnings": warnings or [], "active_or_key_ingredients": ingredients or [],
            },
            "entities": {"ingredients": ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


FISH_OIL_BRAND = "配方時代"
FISH_OIL_PRODUCT = "配方時代 85% 高濃度頂級魚油"
FISH_OIL_INGREDIENTS = ["挪威高濃度魚油", "TG魚油", "混合濃縮生育醇（維生素E）"]
FISH_OIL_USAGE = "每日飯後搭配開水食用，多食無益"
FISH_OIL_WARNINGS = ["正在服用抗凝血劑者、凝血功能不全者、孕婦、糖尿病患者，食用前應先詢問醫師", "含魚類及其製品，魚類過敏者不適合食用"]
MULTI_QUESTION_TEXT = "一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎"


def _seed_fish_oil_bundle(monkeypatch, user_id="u1"):
    """建立配方時代魚油的 collecting bundle（單張圖片，已辨識品牌／品名／
    成分／用法／警語），供多問題測試共用。"""
    main._handle_multimodal_image_receipt(
        user_id,
        _image_pipeline_result(
            brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, usage=FISH_OIL_USAGE,
            warnings=FISH_OIL_WARNINGS, ingredients=FISH_OIL_INGREDIENTS,
            raw_text=f"{FISH_OIL_BRAND} {FISH_OIL_PRODUCT}",
        ),
    )
    return pmb.get_active_bundle_for_owner(user_id)


def _run_fish_oil_multi_question_bundle(monkeypatch, user_text=MULTI_QUESTION_TEXT, use_real_interaction=True):
    """完整跑一次：建立魚油 bundle → 傳多問題文字 → 按開始分析 → 回傳
    push 記錄。Task D 需要真的呼叫 run_knowledge_retrieval()，其餘測試可
    以用 knowledge_fn 停用以加速。"""
    _push_capture(monkeypatch)
    if use_real_interaction:
        _use_real_knowledge_retrieval(monkeypatch)
        monkeypatch.setattr(main, "run_product_retrieval", _fake_product_retrieval_not_found)
        _fake_question_semantic_extraction(
            monkeypatch,
            entities_by_question={
                "可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]},
            },
        )
    else:
        _patch_retrieval(monkeypatch)
    bundle = _seed_fish_oil_bundle(monkeypatch)
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message(bundle["owner_line_user_id"], user_text, bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], bundle["owner_line_user_id"], "tok", _FakeBackgroundTasks()
    )
    return push_sent


# ---------------------------------------------------------------------------
# A. Splitter（測項 1-4）
# ---------------------------------------------------------------------------


def test_a1_four_question_text_splits_into_four_clauses():
    clauses = main.split_user_questions(MULTI_QUESTION_TEXT)
    assert len(clauses) == 4
    assert "一天吃幾顆" in clauses[0]
    assert "有什麼要注意" in clauses[1]
    assert "有哪些成分" in clauses[2]
    assert "可以跟紅麴一起吃嗎" in clauses[3]


def test_a2_two_question_text_splits_into_two_clauses():
    clauses = main.split_user_questions("一天吃幾顆? 有什麼要注意?")
    assert len(clauses) == 2


def test_a3_single_question_stays_one_clause():
    clauses = main.split_user_questions("這個可以跟紅麴一起吃嗎？")
    assert len(clauses) == 1


def test_a4_statement_plus_question_is_not_mis_split():
    clauses = main.split_user_questions("我正在吃魚油，想問可以跟紅麴一起吃嗎？")
    assert len(clauses) == 1
    assert "想問可以跟紅麴一起吃嗎" in clauses[0]


# ---------------------------------------------------------------------------
# B. Bundle accumulation（測項 5-9）
# ---------------------------------------------------------------------------


def test_b5_first_question_appended():
    bundle = pmb.create_bundle("u1")
    result = pmb.append_question(bundle, text="一天吃幾顆？", input_type="text", intent="usage_query")
    assert result["appended"] is True
    assert len(bundle["questions"]) == 1


def test_b6_second_question_appended_first_not_lost():
    bundle = pmb.create_bundle("u1")
    pmb.append_question(bundle, text="一天吃幾顆？", input_type="text", intent="usage_query")
    pmb.append_question(bundle, text="有哪些成分？", input_type="text", intent="ingredient_query")
    texts = [q["text"] for q in bundle["questions"]]
    assert texts == ["一天吃幾顆？", "有哪些成分？"]


def test_b7_normalized_exact_duplicate_not_appended_twice():
    bundle = pmb.create_bundle("u1")
    pmb.append_question(bundle, text="一天吃幾顆？", input_type="text", intent="usage_query")
    result = pmb.append_question(bundle, text="一天吃幾顆？", input_type="text", intent="usage_query")
    assert result["appended"] is False
    assert result["duplicate"] is True
    assert len(bundle["questions"]) == 1


def test_b8_cancel_clears_questions():
    bundle = pmb.create_bundle("u1")
    pmb.append_question(bundle, text="一天吃幾顆？", input_type="text", intent="usage_query")
    pmb.cancel_bundle(bundle)
    assert bundle["questions"] == []


def test_b9_owner_isolation_between_bundles():
    bundle_a = pmb.create_bundle("owner_a")
    bundle_b = pmb.create_bundle("owner_b")
    pmb.append_question(bundle_a, text="一天吃幾顆？", input_type="text", intent="usage_query")
    assert bundle_b["questions"] == []


# ---------------------------------------------------------------------------
# C. Multi-intent（測項 10-13）
# ---------------------------------------------------------------------------


def test_c10_usage_clause_resolves_to_usage_category():
    assert main._resolve_multi_question_category("一天吃幾顆？") == "usage"


def test_c11_warning_clause_resolves_to_warnings_category():
    """classify_intent()「有什麼要注意？」沒有命中任何關鍵字（回傳
    general），必須 fallback 用既有 warning follow-up 分類，不新增
    warning_query intent。"""
    assert classify_intent("有什麼要注意？") == "general"
    assert main._resolve_multi_question_category("有什麼要注意？") == "warnings"


def test_c12_ingredient_clause_resolves_to_ingredients_category():
    assert main._resolve_multi_question_category("有哪些成分？") == "ingredients"


def test_c13_interaction_clause_resolves_to_interaction_category():
    assert main._resolve_multi_question_category("可以跟紅麴一起吃嗎？") == "interaction"


# ---------------------------------------------------------------------------
# D. Interaction P0（測項 14-17，本輪最重要的 correctness fix）
# ---------------------------------------------------------------------------


def test_d14_interaction_clause_isolation_gets_pair_query_assessed_one(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch)
    assert len(push_sent) == 1
    kind, alt, flex = push_sent[0]
    assert kind == "flex"
    answers = _last_created_context(monkeypatch)["question_answers"]
    interaction_answer = next(a for a in answers if a["category"] == "interaction")
    assert interaction_answer["interaction_context_status"] == "pair_query"
    assert len(interaction_answer["assessed_interactions"]) == 1


def test_d15_interaction_answer_mentions_fish_oil_red_yeast_bleeding_risk(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch)
    text = _flex_text(push_sent[0][2])
    assert "魚油" in text or "挪威高濃度魚油" in text
    assert "紅麴" in text
    assert "出血" in text


def test_d16_does_not_show_generic_no_evidence_message(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch)
    text = _flex_text(push_sent[0][2])
    assert "目前資料庫未找到可直接確認的交互作用紀錄" not in text


def test_d17_interaction_checker_not_modified():
    import subprocess

    result = subprocess.run(
        ["git", "diff", "--name-only", "HEAD"],
        cwd=str(BASE_DIR.parent), capture_output=True, text=True,
    )
    changed_files = result.stdout.splitlines()
    assert not any("interaction_checker.py" in f for f in changed_files)


# ---------------------------------------------------------------------------
# E. Ingredient contamination（測項 18-19）
# ---------------------------------------------------------------------------


def test_e18_ingredient_answer_uses_only_bundle_own_ingredients():
    merged = {
        "active_or_key_ingredients": FISH_OIL_INGREDIENTS,
        "merged_product_identity": FISH_OIL_PRODUCT,
    }
    result = main._resolve_ingredients_question_answer(merged)
    assert result["status"] == "found"
    combined = " ".join(result["lines"])
    assert "紅麴" not in combined
    for ingredient in FISH_OIL_INGREDIENTS:
        assert ingredient in combined


def test_e19_ingredients_question_answer_in_full_flow_excludes_red_yeast_rice(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch)
    answers = _last_created_context(monkeypatch)["question_answers"]
    ingredients_answer = next(a for a in answers if a["category"] == "ingredients")
    combined = " ".join(ingredients_answer["lines"])
    assert "紅麴" not in combined


# ---------------------------------------------------------------------------
# F. Compact UI（測項 20-25）
# ---------------------------------------------------------------------------


def test_f20_four_questions_build_exactly_one_primary_flex(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    assert len(push_sent) == 1
    assert push_sent[0][0] == "flex"


def test_f21_primary_flex_is_multi_question_card_not_four_existing_cards(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    _, alt, flex = push_sent[0]
    assert alt == "多問題整理"
    assert flex["header"]["contents"][0]["text"] == "多問題整理"


def test_f22_each_question_block_is_compact(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    text = _flex_text(push_sent[0][2])
    assert "怎麼吃" in text
    assert "要注意什麼" in text
    assert "有哪些成分" in text


def test_f23_footer_buttons_at_most_three(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    _, _, flex = push_sent[0]
    footer_contents = flex.get("footer", {}).get("contents", [])
    buttons = [c for c in footer_contents if c.get("type") == "button"]
    assert len(buttons) <= 3


def test_f24_only_one_disclaimer(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    text = _flex_text(push_sent[0][2])
    assert text.count("僅供參考，非醫療建議，重要決策請諮詢專業人士。") == 1


def test_f25_all_text_and_buttons_have_scaling_true(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    _, _, flex = push_sent[0]
    assert _count_scaling_false_or_missing_on_text_and_buttons(flex) == 0


# ---------------------------------------------------------------------------
# G. >4 questions pagination（測項 26-28）
# ---------------------------------------------------------------------------


def test_g26_five_questions_primary_shows_at_most_four(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(
        monkeypatch,
        user_text="一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎？這個保健食品好嗎？",
        use_real_interaction=False,
    )
    _, _, flex = push_sent[0]
    context = _last_created_context(monkeypatch)
    assert len(context["question_items"]) == 5
    body_titled_blocks = [
        c for c in flex["body"]["contents"]
        if isinstance(c, dict) and c.get("type") == "box" and c.get("contents")
        and isinstance(c["contents"][0], dict) and str(c["contents"][0].get("text", "")).startswith("【")
    ]
    assert len(body_titled_blocks) <= 4


def test_g27_shows_remaining_question_count_note(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(
        monkeypatch,
        user_text="一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎？這個保健食品好嗎？",
        use_real_interaction=False,
    )
    text = _flex_text(push_sent[0][2])
    assert "另外還有 1 個問題已整理" in text


def test_g28_view_more_question_answers_returns_second_page(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(
        monkeypatch,
        user_text="一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎？這個保健食品好嗎？",
        use_real_interaction=False,
    )
    analysis_id = push_sent[0][2]["footer"]["contents"]
    context_analysis_id = _last_created_analysis_id(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback(
        "view_more_question_answers", context_analysis_id, "u1", "token", page="2"
    )
    assert len(reply_sent) == 1
    kind, alt, flex = reply_sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "保健食品好嗎" in text or "產品資訊" in text


# ---------------------------------------------------------------------------
# H. Single-question non-regression（測項 29-32）
# ---------------------------------------------------------------------------


def test_h29_single_usage_question_still_usage_first(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle = _seed_fish_oil_bundle(monkeypatch)
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks())
    kind, alt, flex = push_sent[0]
    assert alt == "食用方式"


def test_h30_single_interaction_question_still_assessed_one(monkeypatch):
    _push_capture(monkeypatch)
    _use_real_knowledge_retrieval(monkeypatch)
    monkeypatch.setattr(main, "run_product_retrieval", _fake_product_retrieval_not_found)
    bundle = _seed_fish_oil_bundle(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"這個可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個可以跟紅麴一起吃嗎", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks())
    _, alt, _ = push_sent[0]
    assert alt == "交互作用查詢"


def test_h31_lutein_effect_question_still_effect_query():
    assert classify_intent("葉黃素有什麼作用") == "effect_query"


def test_h32_product_verification_single_question_unchanged(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle = _seed_fish_oil_bundle(monkeypatch)
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks())
    _, alt, _ = push_sent[0]
    assert alt != "多問題整理"


# ---------------------------------------------------------------------------
# I. Message economy（測項 33-34）
# ---------------------------------------------------------------------------


def test_i33_one_message_four_questions_gets_single_receipt_text(monkeypatch):
    _push_capture(monkeypatch)
    bundle = _seed_fish_oil_bundle(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", MULTI_QUESTION_TEXT, bundle, "token", _FakeBackgroundTasks())
    assert len(reply_sent) == 1
    kind, text = reply_sent[0]
    assert kind == "text"
    assert "4 個問題" in text


def test_i34_does_not_push_four_question_received_flex(monkeypatch):
    _push_capture(monkeypatch)
    bundle = _seed_fish_oil_bundle(monkeypatch)
    # 收圖 receipt 本身可能已經送出一則訊息，這裡在傳送多問題文字「之前」
    # 重新歸零 push 記錄，只驗證這次文字訊息本身有沒有額外 push 任何 Flex。
    push_sent = _push_capture(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", MULTI_QUESTION_TEXT, bundle, "token", _FakeBackgroundTasks())
    flex_pushes = [item for item in push_sent if item[0] == "flex"]
    flex_replies = [item for item in reply_sent if item[0] == "flex"]
    assert len(flex_pushes) == 0
    assert len(flex_replies) == 0


# ---------------------------------------------------------------------------
# J. Insufficient per-item（測項 35）
# ---------------------------------------------------------------------------


def test_j35_one_insufficient_question_does_not_block_others(monkeypatch):
    """4 題中，成分資料完整但沒有 usage（usage=None）時，usage 這一題應該
    顯示資訊不足，其餘 3 題（warnings／ingredients／interaction）必須仍
    正常作答。"""
    _push_capture(monkeypatch)
    _use_real_knowledge_retrieval(monkeypatch)
    monkeypatch.setattr(main, "run_product_retrieval", _fake_product_retrieval_not_found)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, usage=None,
            warnings=FISH_OIL_WARNINGS, ingredients=FISH_OIL_INGREDIENTS,
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", MULTI_QUESTION_TEXT, bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks())

    answers = _last_created_context(monkeypatch)["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert by_category["usage"]["status"] == "insufficient"
    assert by_category["warnings"]["status"] == "found"
    assert by_category["ingredients"]["status"] == "found"
    assert by_category["interaction"]["status"] == "found"


# ---------------------------------------------------------------------------
# K. Recent context（測項 36-38）
# ---------------------------------------------------------------------------


def test_k36_multi_question_finalize_creates_recent_pointer(monkeypatch):
    _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    assert main._get_recent_analysis_context("u1") is not None


def test_k37_follow_up_after_multi_question_finalize_still_works(monkeypatch):
    _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    recent_context = main._get_recent_analysis_context("u1")
    assert recent_context is not None
    handled = main._handle_follow_up_question(
        "u1", "一天吃幾顆", "token2", _FakeBackgroundTasks(), recent_context
    )
    assert handled is True


def test_k38_new_topic_after_multi_question_does_not_carry_fish_oil_context(monkeypatch):
    _run_fish_oil_multi_question_bundle(monkeypatch, use_real_interaction=False)
    recent_context = main._get_recent_analysis_context("u1")
    assert main._is_follow_up_new_topic("葉黃素有什麼作用") is True


# ---------------------------------------------------------------------------
# Section 20：Function-level Acceptance Case
# ---------------------------------------------------------------------------


def test_acceptance_case_fish_oil_four_questions_full_flow(monkeypatch):
    push_sent = _run_fish_oil_multi_question_bundle(monkeypatch)
    assert len(push_sent) == 1
    kind, alt, flex = push_sent[0]
    assert kind == "flex" and alt == "多問題整理"

    context = _last_created_context(monkeypatch)
    assert len(context["question_items"]) == 4
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}

    assert by_category["usage"]["status"] == "found"
    assert "每日飯後" in " ".join(by_category["usage"]["lines"])

    assert by_category["warnings"]["status"] == "found"
    warnings_text = " ".join(by_category["warnings"]["lines"])
    assert "抗凝血" in warnings_text or "魚類" in warnings_text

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
    assert "不建議直接一起使用" in interaction_text


# ---------------------------------------------------------------------------
# 測試小工具：從最近一次呼叫 analysis_context.create_analysis_context() 取回
# 完整 context／analysis_id，不需要另外攔截 push_flex 的 analysis_id 參數
# （多問題卡的 analysis_id 藏在 postback data 字串裡，直接查表更穩定）。
# ---------------------------------------------------------------------------


def _last_created_context(monkeypatch) -> dict:
    owner_entries = [
        entry for entry in analysis_context._STORE.values() if entry.get("owner_user_id") == "u1"
    ]
    assert owner_entries, "沒有任何 analysis_context 被建立"
    return max(owner_entries, key=lambda e: e["created_at"])


def _last_created_analysis_id(monkeypatch) -> str:
    return _last_created_context(monkeypatch)["analysis_id"]
