"""Professor Release Round B.2.4 — Analysis Readiness Barrier、Compact
Insufficient UX、Message Economy、Recent Analysis Follow-up Context。

真實 LINE 新發現的 4 個問題（見 Section 0）：

A/B. 使用者傳 2 張照片後按開始分析，系統先輸出一張很長的「目前資訊
     不足」，但數秒後同一批照片其實可以正常辨識——不是資料庫查無資料，
     是 finalize 比 image semantic processing 更早執行（readiness race）。
C.   收集照片階段 Flex Card 太多（collection card + ready card + question
     recorded card），造成視覺負擔。
D.   分析完成後，沒有明確保證使用者可以自然追問「那一天吃幾顆？」「有
     什麼要注意？」「那這個跟紅麴呢？」「資料來源呢？」。

本輪不修改 interaction_checker.py、Neo4j/Supabase schema/data、HAS_EFFECT
data、interaction severity/scoring、semantic extraction prompt、URL/Scam
flow、Profile schema、Flex scaling、Pending Bundle 架構本身，不建立
unrestricted 通用聊天記憶——Recent Analysis 只是一個 owner→analysis_id
的最小 pointer，真正資料仍在 analysis_context store。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import datetime as dt

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main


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


def _capture_all(monkeypatch):
    return _reply_capture(monkeypatch), _push_capture(monkeypatch)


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


def _image_pipeline_result(*, brand=None, product=None, raw_text="營養標示 成分", active_or_key_ingredients=None):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": raw_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product,
                "brand_name": brand,
                "active_or_key_ingredients": active_or_key_ingredients or [],
            },
            "entities": {"ingredients": active_or_key_ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _fake_question_semantic_extraction(monkeypatch, entities_by_question: dict | None = None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _product_pipeline_result(
    *, product_name="配方時代85%高濃度頂級魚油", brand_name="配方時代",
    usage=None, warnings=None, allergen_info=None, ingredients=None, active_ingredients=None,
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
                "allergen_info": allergen_info or [],
                "ingredients": ingredients or [],
                "active_or_key_ingredients": active_ingredients or [],
            },
            "entities": {
                "ingredients": active_ingredients or [],
                "products": [product_name] if product_name else [],
                "brands": [brand_name] if brand_name else [],
            },
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _create_recent_analysis(monkeypatch, user_id="u1", **kwargs):
    """建立一筆真正成功的 Product Verification analysis_context，並確認
    recent analysis pointer 被正確設定——供 follow-up 測試沿用。"""
    push_sent = _push_capture(monkeypatch)
    pipeline_result = _product_pipeline_result(**kwargs)
    main._push_pipeline_report_with_intent(user_id, pipeline_result, "product_query")
    assert user_id in main.RECENT_ANALYSIS_BY_OWNER
    return push_sent


# ---------------------------------------------------------------------------
# Tests — Readiness Race（Section 31，測項 1-10）
# ---------------------------------------------------------------------------


def test_two_reserved_images_start_immediately_no_final_report(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pmb.reserve_image_slot("u1")
    bundle, _ = pmb.reserve_image_slot("u1")

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "還有 2 張照片正在整理" in reply_sent[0][1]
    assert push_sent == []
    assert pmb.get_active_bundle_for_owner("u1") is not None


def test_reserved_item_bundle_not_ready():
    bundle, _ = pmb.reserve_image_slot("u1")
    assert pmb.is_bundle_ready(bundle) is False


def test_processing_item_bundle_not_ready():
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.mark_item_processing(bundle, reservation["item_id"])
    assert pmb.is_bundle_ready(bundle) is False


def test_all_ready_bundle_ready():
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, reservation["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    assert pmb.is_bundle_ready(bundle) is True


def test_one_ready_one_processing_not_ready():
    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, r1["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    pmb.mark_item_processing(bundle, r2["item_id"])
    assert pmb.is_bundle_ready(bundle) is False


def test_all_failed_no_risk_agent(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.mark_item_processing_failed(bundle, reservation["item_id"])

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "無法順利整理" in reply_sent[0][1] or "都無法" in reply_sent[0][1] or "失敗" in reply_sent[0][1]
    assert push_sent == []


def test_start_requested_last_image_ready_auto_starts_once(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle, r1 = pmb.reserve_image_slot("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert bundle["start_requested"] is True

    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"analysis_text": ""},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "配方時代", "product_name": "測試魚油",
                    "active_or_key_ingredients": ["Omega-3"],
                    "usage": "每日1顆",
                },
                "entities": {"ingredients": ["Omega-3"]}, "claims": [],
            },
        },
    )
    push_sent2 = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], r1["item_id"])

    finalize_calls = sum(1 for kind, *_ in push_sent2 if kind == "flex")
    assert finalize_calls == 1
    assert pmb.get_active_bundle_for_owner("u1") is None


def test_two_workers_finish_concurrently_finalize_once():
    import threading

    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    bundle["start_requested"] = True
    barrier = threading.Barrier(2)
    results = []

    def _worker(item_id):
        barrier.wait()
        pmb.fill_reserved_image_item(
            bundle, item_id, semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
        )
        results.append(pmb.check_and_consume_auto_start(bundle))

    t1 = threading.Thread(target=_worker, args=(r1["item_id"],))
    t2 = threading.Thread(target=_worker, args=(r2["item_id"],))
    t1.start(); t2.start()
    t1.join(); t2.join()
    assert results.count(True) == 1


def test_risk_agent_never_receives_empty_bundle_while_processing(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_push_pipeline_report_with_intent", lambda *a, **k: calls.append((a, k)))
    bundle, _ = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    # r2 仍是 reserved，直接呼叫 finalize（模擬異常呼叫路徑），readiness
    # barrier 必須擋下，不得執行到 _push_pipeline_report_with_intent。
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert calls == []


def test_product_retrieval_never_receives_empty_bundle_while_processing(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "run_product_retrieval", lambda **kw: calls.append(kw))
    monkeypatch.setattr(main, "run_knowledge_retrieval", _fake_knowledge_retrieval_disabled)
    bundle, _ = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert calls == []


# ---------------------------------------------------------------------------
# Tests — Insufficient（Section 32，測項 11-18）
# ---------------------------------------------------------------------------


def test_true_insufficient_compact_flex(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent2 = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    kind, alt, flex = push_sent2[0]
    assert kind == "flex" and alt == "資料還不夠完整"
    text = _flex_text(flex)
    assert "資料還不夠完整" in text


def test_insufficient_no_success_recognition_wording(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    _, _, flex = push_sent[0]
    text = _flex_text(flex)
    assert "已成功辨識" not in text
    assert "已查詢完成" not in text
    assert "分析完成" not in text


def test_insufficient_card_no_generic_risk_sections(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    _, _, flex = push_sent[0]
    text = _flex_text(flex)
    for forbidden in ("AI 分析摘要", "本次重點", "呷安心建議", "詳細產品資訊", "法規提醒", "主要宣稱", "其他宣稱"):
        assert forbidden not in text


def test_insufficient_no_unnecessary_doctor_advice(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    _, _, flex = push_sent[0]
    text = _flex_text(flex)
    assert "非必要詢問醫師" not in text


def test_insufficient_no_supabase_technical_name(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    _, _, flex = push_sent[0]
    assert "Supabase" not in _flex_text(flex)


def test_insufficient_no_neo4j_technical_name(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    _, _, flex = push_sent[0]
    assert "Neo4j" not in _flex_text(flex) and "neo4j" not in _flex_text(flex)


def test_insufficient_no_local_csv_technical_name(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    _, _, flex = push_sent[0]
    assert "local_health_interaction_csv" not in _flex_text(flex)


def test_processing_not_ready_never_builds_insufficient_flex(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "build_compact_insufficient_flex", lambda bundle_id: calls.append(bundle_id) or {})
    bundle, _ = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert calls == []


# ---------------------------------------------------------------------------
# Tests — Message Economy（Section 33，測項 19-25）
# ---------------------------------------------------------------------------


def test_first_image_gets_collection_flex(monkeypatch):
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    assert sent[0][0] == "flex"


def test_second_image_text_only(monkeypatch):
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    assert sent[1][0] == "text"


def test_third_image_text_only(monkeypatch):
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    assert sent[2][0] == "text"


def test_question_receipt_text_only(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    assert reply_sent[0][0] == "text"
    assert "已記下問題" in reply_sent[0][1]


def test_ready_no_start_requested_text_only(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {"tool_stage": {"analysis_text": ""}, "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []}},
    )
    push_sent2 = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], reservation["item_id"])
    # RA-3：完全沒有文字／identity 時，domain 分類是 uncertain，這裡除了
    # 既有的「已整理完成」ready 通知外，還會多一則 uncertain 提示（見
    # MULTIMODAL_UNCERTAIN_DOMAIN_TEXT）；本測試只關心 ready 通知本身仍是
    # 文字、不是 Flex，不要求它一定排在第一個。
    assert all(kind == "text" for kind, _ in push_sent2)
    assert any("已整理完成" in text for kind, text in push_sent2)


def test_ready_with_start_requested_no_ready_message_auto_start(monkeypatch):
    _patch_retrieval(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"analysis_text": "營養標示 成分"},
            "combined_semantic_result": {"label_information": {"brand_name": "配方時代"}, "entities": {}, "claims": []},
        },
    )
    push_sent = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], reservation["item_id"])
    # 不應該出現「已整理完成」的 ready 通知，只有進度文字 + 最終結果。
    assert not any("已整理完成" in text for kind, text in push_sent if kind == "text")
    assert any(text == main.MULTIMODAL_AUTO_START_PROGRESS_TEXT for kind, text in push_sent if kind == "text")


def test_only_one_collection_flex_per_bundle(monkeypatch):
    sent = _push_capture(monkeypatch)
    for _ in range(5):
        main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="配方時代"))
    flex_count = sum(1 for kind, *_ in sent if kind == "flex")
    assert flex_count == 1


# ---------------------------------------------------------------------------
# Tests — Follow-up（Section 34，測項 26-38）
# ---------------------------------------------------------------------------


def test_followup_usage_uses_previous_usage(monkeypatch):
    _create_recent_analysis(monkeypatch, usage="每日1-2顆，飯後食用")
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "那一天吃幾顆？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    assert "每日1-2顆，飯後食用" in reply_sent[0][1]
    assert "不得" not in reply_sent[0][1]


def test_followup_warnings_uses_previous_warnings(monkeypatch):
    _create_recent_analysis(monkeypatch, warnings=["孕婦或哺乳期婦女使用前請諮詢醫師"])
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "有什麼要注意？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    assert "孕婦或哺乳期婦女使用前請諮詢醫師" in reply_sent[0][1]


def test_followup_ingredients_uses_previous_ingredients(monkeypatch):
    _create_recent_analysis(monkeypatch, active_ingredients=["Omega-3", "挪威高濃度魚油", "TG魚油"])
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "有哪些成分？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    assert "Omega-3" in reply_sent[0][1]


def test_followup_full_ingredients_uses_full_label(monkeypatch):
    _create_recent_analysis(
        monkeypatch,
        active_ingredients=["魚油"],
        ingredients=["魚油", "維生素E", "明膠", "甘油", "水"],
    )
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "全部成分呢？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    text = reply_sent[0][1]
    assert "維生素E" in text and "明膠" in text


def test_followup_sources_uses_previous_provenance(monkeypatch):
    _create_recent_analysis(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "資料來源呢？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    assert reply_sent  # 至少有回覆（不論是官方紀錄未取得或包裝辨識區塊）


def test_followup_interaction_with_previous_product_context(monkeypatch):
    _create_recent_analysis(monkeypatch, active_ingredients=["魚油"])
    _fake_question_semantic_extraction(monkeypatch, {"那這個跟紅麴呢？": {"products": [], "brands": [], "ingredients": ["紅麴"]}})
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "那這個跟紅麴呢？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    assert any(kind == "flex" for kind, *_ in push_sent)


def test_followup_fish_oil_red_yeast_assessed_interactions_one(monkeypatch):
    _create_recent_analysis(monkeypatch, active_ingredients=["魚油"])
    _fake_question_semantic_extraction(monkeypatch, {"這個可以跟紅麴一起吃嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}})
    _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    main._handle_follow_up_question(
        "u1", "這個可以跟紅麴一起吃嗎？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    assert interaction_contexts
    assert len(interaction_contexts[-1].get("interaction_warnings") or []) == 1


def test_followup_thanks_no_pipeline(monkeypatch):
    _create_recent_analysis(monkeypatch)
    calls = []
    monkeypatch.setattr(main, "classify_intent", lambda text: calls.append(text) or "general")
    handled = main._handle_follow_up_question(
        "u1", "謝謝", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is False  # 不是任何 follow-up 類型，交回一般流程（既有非行動性文字 guard 接手）
    assert main._is_non_actionable_contextual_text("謝謝") is True


def test_expired_context_no_silent_carryover(monkeypatch):
    _create_recent_analysis(monkeypatch)
    pointer = main.RECENT_ANALYSIS_BY_OWNER["u1"]
    pointer["created_at"] = dt.datetime.now() - dt.timedelta(seconds=main.RECENT_ANALYSIS_TTL_SECONDS + 1)
    assert main._get_recent_analysis_context("u1") is None
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_new_explicit_product_no_previous_context_contamination(monkeypatch):
    _create_recent_analysis(monkeypatch, product_name="配方時代85%高濃度頂級魚油", brand_name="配方時代")
    _fake_question_semantic_extraction(
        monkeypatch, {"葉黃素有什麼作用？": {"products": [], "brands": [], "ingredients": ["葉黃素"]}}
    )
    assert main._is_follow_up_new_topic("葉黃素有什麼作用？") is True
    handled_kind = main._classify_follow_up_question("葉黃素有什麼作用？")
    assert handled_kind is not None  # 關鍵字本身會命中（有什麼作用），但下一步應被新主題判斷擋下
    context = main._get_recent_analysis_context("u1")
    assert context is not None
    reply_sent = _reply_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "葉黃素有什麼作用？", "token", _FakeBackgroundTasks(), context
    )
    assert handled is False
    assert reply_sent == []


def test_owner_isolation_user_b_no_access_to_user_a_context(monkeypatch):
    _create_recent_analysis(monkeypatch, user_id="userA", product_name="配方時代85%高濃度頂級魚油")
    assert main._get_recent_analysis_context("userB") is None


def test_hard_conflict_no_recent_analysis_pointer(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", active_or_key_ingredients=["Omega-3"])
    )
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="維滿商品", product="SINSTON-GPH Cap", active_or_key_ingredients=["山楂萃取物"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")
    assert any(alt == "照片看起來是不同產品" for kind, alt, *_ in push_sent if kind == "flex")
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


def test_cancel_no_recent_analysis_pointer(monkeypatch):
    _create_recent_analysis(monkeypatch)
    assert "u1" in main.RECENT_ANALYSIS_BY_OWNER
    bundle, _ = pmb.reserve_image_slot("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "cancel_multimodal_bundle", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "u1" not in main.RECENT_ANALYSIS_BY_OWNER


# ---------------------------------------------------------------------------
# Tests — Function-Level Acceptance（Section 36）
# ---------------------------------------------------------------------------


def test_case_a_fast_start_race_no_insufficient_then_auto_normal(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "還有 2 張照片正在整理" in reply_sent[0][1]
    assert not any(alt == "資料還不夠完整" for kind, alt, *_ in push_sent if kind == "flex")

    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"analysis_text": ""},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "配方時代", "product_name": "85%高濃度頂級魚油",
                    "active_or_key_ingredients": ["Omega-3"],
                    "usage": "每日1-2顆",
                },
                "entities": {"ingredients": ["Omega-3"]}, "claims": [],
            },
        },
    )
    push_sent2 = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "m1", bundle["bundle_id"], r1["item_id"])
    main._run_image_analysis_and_push("u1", "m2", bundle["bundle_id"], r2["item_id"])
    assert any(kind == "flex" and alt not in ("資料還不夠完整",) for kind, alt, *_ in push_sent2 if kind == "flex")


def test_case_b_true_insufficient_compact_card(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    kind, alt, flex = push_sent[0]
    assert alt == "資料還不夠完整"


def test_case_c_normal_product_no_insufficient(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油（高濃度魚油）", active_or_key_ingredients=["魚油"])
    )
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="配方時代85%高濃度頂級魚油", active_or_key_ingredients=["挪威高濃度魚油"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")
    assert any(alt == "產品查詢" for kind, alt, *_ in push_sent if kind == "flex")
    assert not any(alt == "資料還不夠完整" for kind, alt, *_ in push_sent if kind == "flex")


def test_case_d_followup_usage_no_reask_product_name(monkeypatch):
    _create_recent_analysis(monkeypatch, usage="每日一顆")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_follow_up_question(
        "u1", "那一天吃幾顆？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    text = reply_sent[0][1]
    assert "每日一顆" in text
    assert "產品名稱" not in text
    assert "資訊不足" not in text


def test_case_e_followup_interaction_assessed_one(monkeypatch):
    _create_recent_analysis(monkeypatch, active_ingredients=["魚油"])
    _fake_question_semantic_extraction(
        monkeypatch, {"這個可以跟紅麴一起吃嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    _reply_capture(monkeypatch)
    _push_capture(monkeypatch)
    main._handle_follow_up_question(
        "u1", "這個可以跟紅麴一起吃嗎？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    assert len(interaction_contexts[-1].get("interaction_warnings") or []) == 1


def test_followup_bare_ne_phrasing_still_routes_to_interaction(monkeypatch):
    """「那這個跟紅麴呢？」——Round B.2.5 之前，interaction_context_classifier.py
    （不得修改的既有規則）看不懂省略句缺乏「嗎／一起吃／可以」等明確詢問
    標記，會保守分類成 product_only。Round B.2.5 新增 Structured Pair
    Override（_apply_contextual_pair_override()）後，這裡改為驗證
    assessed_interactions 正確等於 1（見 test_professor_release_round_b25.py
    的完整覆蓋），不再只驗證「有路由」。"""
    _create_recent_analysis(monkeypatch, active_ingredients=["魚油"])
    _fake_question_semantic_extraction(
        monkeypatch, {"那這個跟紅麴呢？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    handled = main._handle_follow_up_question(
        "u1", "那這個跟紅麴呢？", "token", _FakeBackgroundTasks(), main._get_recent_analysis_context("u1")
    )
    assert handled is True
    assert reply_sent  # 等待訊息
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent if kind == "flex")
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    assert interaction_contexts
    assert len(interaction_contexts[-1].get("interaction_warnings") or []) == 1


def test_case_f_new_topic_no_fish_oil_context_merge(monkeypatch):
    _create_recent_analysis(monkeypatch, product_name="配方時代85%高濃度頂級魚油", active_ingredients=["魚油"])
    _fake_question_semantic_extraction(
        monkeypatch, {"葉黃素有什麼作用？": {"products": [], "brands": [], "ingredients": ["葉黃素"]}}
    )
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question(
        "u1", "葉黃素有什麼作用？", "token", _FakeBackgroundTasks(), context
    )
    assert handled is False
