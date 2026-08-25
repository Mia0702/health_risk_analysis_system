"""Professor Release Round B.2.5 — Elliptical Interaction Follow-up Closure
& Final LINE Acceptance Preparation。

Round B.2.4 已支援完整問句的交互作用追問：

最近分析產品：配方時代 85% 高濃度頂級魚油
User：「這個可以跟紅麴一起吃嗎？」
→ interaction_query → pair_query → 魚油 × 紅麴 → assessed_interactions=1

但省略句「那這個跟紅麴呢？」因為
knowledge_retrieval/src/interaction_context_classifier.py（不得修改的既有
規則）的 _HYPOTHETICAL_OR_QUESTION_PATTERN 看不懂「呢」這種省略問句語氣，
會保守分類成 interaction_context_status=product_only、
assessed_interactions=0，與 Recent Analysis Follow-up UX 不一致。

本輪新增 Structured Pair Override（main.py::_apply_contextual_pair_override()）
——只在「呼叫端已經結構化判斷出這是一句 elliptical interaction
follow-up」時才可能生效，且只沿用 run_knowledge_retrieval() 真實查到的
potential_interactions 當作 assessed（不 fabricate 任何交互作用結果／
severity／evidence／relation），完全不修改 interaction_checker.py／
interaction_context_classifier.py 本身，也不合成假的 raw sentence
（B.2 Task 11 已經證明過那會引入 ENTITY_ALIASES 誤判的新錯誤）。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import datetime as dt

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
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


def _fake_knowledge_retrieval_no_evidence(semantic_input, save_outputs=False):
    return {
        "knowledge_status": "not_found",
        "interaction_results": [],
        "potential_interactions": [],
        "query": {"subjects": [], "objects": []},
        "interaction_context_status": "product_only",
        "interaction_risk_scope": "informational",
        "user_mentioned_items": [],
        "confirmed_user_items": [],
        "negated_user_items": [],
        "requested_pair_items": [],
        "assessed_interactions": [],
        "confirmed_interactions": [],
    }


def _patch_retrieval(monkeypatch, product_fn=None, knowledge_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", knowledge_fn or _fake_knowledge_retrieval_disabled)


def _use_real_knowledge_retrieval(monkeypatch):
    """交互作用相關測試需要真的查本地交互作用資料集（魚油×紅麴既有測試
    資料），不能用 disabled fake。"""
    monkeypatch.setattr(main, "run_knowledge_retrieval", researcher_agent.run_knowledge_retrieval)


def _fake_question_semantic_extraction(monkeypatch, entities_by_question: dict | None = None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _product_pipeline_result(
    *, product_name="配方時代85%高濃度頂級魚油", brand_name="配方時代",
    usage=None, warnings=None, ingredients=None,
    active_ingredients=("Omega-3", "挪威高濃度魚油", "rTG魚油", "魚油"),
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
                "ingredients": ingredients or [],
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
    """建立一筆真正成功的配方時代魚油 Product Verification analysis_context
    （成分證據為 Omega-3／挪威高濃度魚油／rTG魚油／魚油，不是直接把
    display product_name 當成分），確認 recent analysis pointer 正確設定。
    """
    _patch_retrieval(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    pipeline_result = _product_pipeline_result(**kwargs)
    main._push_pipeline_report_with_intent(user_id, pipeline_result, "product_query")
    assert user_id in main.RECENT_ANALYSIS_BY_OWNER
    return push_sent


def _run_elliptical_followup(monkeypatch, user_text, new_terms=("紅麴",), user_id="u1"):
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {user_text: {"products": [], "brands": [], "ingredients": list(new_terms)}}
    )
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    context = main._get_recent_analysis_context(user_id)
    handled = main._handle_follow_up_question(
        user_id, user_text, "token", _FakeBackgroundTasks(), context
    )
    return handled, reply_sent, push_sent


def _latest_interaction_context():
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    return interaction_contexts[-1] if interaction_contexts else None


# ---------------------------------------------------------------------------
# Tests — Elliptical Interaction（Section 13，測項 1-10）
# ---------------------------------------------------------------------------


def test_that_this_with_red_yeast_ne_is_contextual_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, reply_sent, push_sent = _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_this_with_red_yeast_ne_is_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, _, push_sent = _run_elliptical_followup(monkeypatch, "這個跟紅麴呢？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_it_with_red_yeast_ne_is_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, _, push_sent = _run_elliptical_followup(monkeypatch, "它跟紅麴呢？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_bare_gen_with_red_yeast_ne_is_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, _, push_sent = _run_elliptical_followup(monkeypatch, "那跟紅麴呢？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_this_brand_and_red_yeast_ne_is_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, _, push_sent = _run_elliptical_followup(monkeypatch, "這款和紅麴呢？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_explicit_full_question_still_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, _, push_sent = _run_elliptical_followup(monkeypatch, "這個可以跟紅麴一起吃嗎？")
    assert handled is True
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_fish_oil_red_yeast_assessed_interactions_one(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    context = _latest_interaction_context()
    assert context is not None
    assert len(context.get("interaction_warnings") or []) == 1


def test_severity_and_evidence_from_existing_engine_only(monkeypatch):
    """assessed_interactions 的內容必須來自真正的 run_knowledge_retrieval()
    查詢結果（severity／reason_mechanism 都是既有 CSV／interaction_checker.py
    算好的），不是自己組出來的假資料。"""
    _create_recent_fish_oil_analysis(monkeypatch)
    _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    context = _latest_interaction_context()
    warning = (context.get("interaction_warnings") or [])[0]
    assert warning.get("subject") and warning.get("object")
    assert warning.get("severity") in ("high", "medium", "low", "unknown")


def test_no_interaction_evidence_never_says_safe(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    monkeypatch.setattr(main, "run_knowledge_retrieval", _fake_knowledge_retrieval_no_evidence)
    _fake_question_semantic_extraction(
        monkeypatch, {"那這個跟某某食品呢？": {"products": [], "brands": [], "ingredients": ["某某食品"]}}
    )
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question(
        "u1", "那這個跟某某食品呢？", "token", _FakeBackgroundTasks(), context
    )
    assert handled is True
    kind, alt, flex = push_sent[0]
    text = _flex_text(flex)
    # 不得出現肯定式的「安全」宣稱（例如「這是安全的」）；既有文案裡的
    # 「不代表產品絕對安全」是否定句，屬於正確的安全不變量文案，不算違規。
    assert "這是安全的" not in text
    assert "可以放心" not in text
    assert "沒問題" not in text
    assert "可以一起吃" not in text
    assert "不代表一定沒有風險" in text or "不代表產品絕對安全" in text or "未找到可直接確認" in text


def test_requested_item_does_not_mutate_recent_product_ingredients(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "有哪些成分？", "token", _FakeBackgroundTasks(), context)
    text = reply_sent[0][1]
    assert "紅麴" not in text
    assert "Omega-3" in text


# ---------------------------------------------------------------------------
# Tests — Non Interaction（Section 14，測項 11-18）
# ---------------------------------------------------------------------------


def test_that_this_alone_not_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "那這個呢？", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert push_sent == []
    assert not any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_bare_red_yeast_ne_not_automatically_pair(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "那紅麴呢？", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert not any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")


def test_this_how_to_eat_is_usage(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, usage="每日1-2顆，飯後食用")
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "這個怎麼吃？", "token", _FakeBackgroundTasks(), context)
    assert handled is True
    assert "每日1-2顆，飯後食用" in reply_sent[0][1]


def test_what_to_watch_out_for_is_warnings(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, warnings=["凝血功能異常者請先諮詢醫師"])
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "有什麼要注意？", "token", _FakeBackgroundTasks(), context)
    assert handled is True
    assert "凝血功能異常者請先諮詢醫師" in reply_sent[0][1]


def test_what_ingredients_is_ingredients(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "有哪些成分？", "token", _FakeBackgroundTasks(), context)
    assert handled is True
    assert "Omega-3" in reply_sent[0][1]


def test_lutein_effect_is_new_effect_query(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"葉黃素有什麼作用？": {"products": [], "brands": [], "ingredients": ["葉黃素"]}}
    )
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "葉黃素有什麼作用？", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert reply_sent == []


def test_thanks_is_chatter_only(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "謝謝", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert main._is_non_actionable_contextual_text("謝謝") is True


def test_ok_is_chatter_only(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "好", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert main._is_non_actionable_contextual_text("好") is True


# ---------------------------------------------------------------------------
# Tests — Context Reset（Section 15，測項 19-24）
# ---------------------------------------------------------------------------


def test_new_image_no_old_product_carryover(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    assert "u1" in main.RECENT_ANALYSIS_BY_OWNER
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        {
            "pipeline": {"input_type": "image"},
            "original_input": {"image_path": "img.jpg"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
            "combined_semantic_result": {
                "label_information": {"product_name": "葉黃素膠囊", "brand_name": "測試品牌"},
                "entities": {}, "claims": [],
            },
            "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        },
    )
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_new_url_no_old_product_carryover(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    assert "u1" in main.RECENT_ANALYSIS_BY_OWNER
    main._clear_recent_analysis("u1")
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_cancel_makes_recent_pointer_invalid(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    bundle, _ = pmb.reserve_image_slot("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "cancel_multimodal_bundle", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_hard_conflict_no_recent_pointer(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        {
            "pipeline": {"input_type": "image"},
            "original_input": {"image_path": "a.jpg"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
            "combined_semantic_result": {
                "label_information": {
                    "product_name": "85%高濃度頂級魚油", "brand_name": "配方時代",
                    "active_or_key_ingredients": ["Omega-3"],
                },
                "entities": {}, "claims": [],
            },
            "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        },
    )
    main._handle_multimodal_image_receipt(
        "u1",
        {
            "pipeline": {"input_type": "image"},
            "original_input": {"image_path": "b.jpg"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
            "combined_semantic_result": {
                "label_information": {
                    "product_name": "SINSTON-GPH Cap", "brand_name": "維滿商品",
                    "active_or_key_ingredients": ["山楂萃取物"],
                },
                "entities": {}, "claims": [],
            },
            "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        },
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")
    assert any(alt == "照片看起來是不同產品" for kind, alt, *_ in push_sent if kind == "flex")
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_ttl_expired_no_carryover(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    pointer = main.RECENT_ANALYSIS_BY_OWNER["u1"]
    pointer["created_at"] = dt.datetime.now() - dt.timedelta(seconds=main.RECENT_ANALYSIS_TTL_SECONDS + 1)
    assert main._get_recent_analysis_context("u1") is None
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_owner_isolation_a_b(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, user_id="userA")
    assert main._get_recent_analysis_context("userB") is None


# ---------------------------------------------------------------------------
# Tests — Function-Level Acceptance（Section 17）
# ---------------------------------------------------------------------------


def test_case_a_contextual_followup_pair_query(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    handled, reply_sent, push_sent = _run_elliptical_followup(monkeypatch, "那這個跟紅麴呢？")
    assert handled is True
    kind, alt, flex = push_sent[0]
    assert alt == "交互作用查詢"
    text = _flex_text(flex)
    assert "不建議直接一起使用" in text
    context = _latest_interaction_context()
    assert len(context.get("interaction_warnings") or []) == 1


def test_case_b_how_to_eat_reads_previous_usage(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch, usage="每日1-2顆")
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "這個怎麼吃？", "token", _FakeBackgroundTasks(), context)
    assert "每日1-2顆" in reply_sent[0][1]


def test_case_c_ingredients_excludes_red_yeast(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "有哪些成分？", "token", _FakeBackgroundTasks(), context)
    assert "紅麴" not in reply_sent[0][1]


def test_case_d_lutein_effect_no_fish_oil_context(monkeypatch):
    _create_recent_fish_oil_analysis(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"葉黃素有什麼作用？": {"products": [], "brands": [], "ingredients": ["葉黃素"]}}
    )
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", "葉黃素有什麼作用？", "token", _FakeBackgroundTasks(), context)
    assert handled is False
    assert reply_sent == []
