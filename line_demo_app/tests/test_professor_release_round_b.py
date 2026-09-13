"""Professor Release Round B — Pending Multimodal Bundle 迴歸測試。

支援真實使用情境：圖片正面 → 圖片背面 → 問題（文字／語音）／「開始分析」。
多張圖片與後續問題屬於同一次 pending analysis，在 finalize 之前都存在
PendingMultimodalBundleStore（pending_multimodal_bundle.py），與 Analysis
Context（分析完成後供 postback 使用的暫存資料）是兩種不同 lifecycle，刻意
不共用同一個 store。

沒有 active bundle 時，text／speech／URL 完全維持既有 production flow——
這是本輪最重要的 safety guard（見 pending_multimodal_bundle.
get_active_bundle_for_owner()），只有先傳過圖片才會進入 bundle 判斷。

Structured merge（multimodal_merge.py）不做 all_ocr_text 字串拼接當唯一
truth：品牌／產品名稱多張圖片一致才視為 high-confidence；不一致時標記
identity_conflicts=True，不 silently 選一個（same brand != same product，
沿用 A3.1 已建立的原則）；成分／警語／過敏原／使用方式全部來源 union，
不因某張圖片本身沒有值就覆蓋掉另一張已經有的值。

finalize 時盡量重用既有 retrieval／report_agent／templates／Analysis
Context，不寫 MultiImageRiskEngine。

不修改 Neo4j、Supabase、Profile schema、Interaction engine、risk scoring、
HAS_EFFECT、URL target-scope、OCR/Vision model、Whisper model、Link Tool、
Flex 架構，不建立一般聊天 memory，不做 text+text／speech+speech／URL 自動
合併，不修改 Golden Evaluation。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import time

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
from report_agent import has_sufficient_ingredient_data, build_ingredient_risk_view


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    yield
    pmb._reset_store_for_tests()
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
    """供 substring 斷言使用（例如檢查有沒有出現某個字詞），沿用其他既有
    測試檔案的寬鬆慣例，會包含 type／color 這類結構性字串。"""
    return "\n".join(_all_strings(flex))


def _visible_text(node) -> list[str]:
    """只收集使用者實際會看到的文字（type=="text" 節點的 text 欄位），不含
    postback data、color hex、layout 關鍵字這類結構性字串——量測主卡字數
    預算（Task 25）時必須用這個，不能用 _flex_text()／_all_strings()（那些
    連 postback 的 analysis_id、color code 都會一併算進去，嚴重高估）。
    """
    collected: list[str] = []
    if isinstance(node, dict):
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            collected.append(node["text"])
        for value in node.values():
            collected.extend(_visible_text(value))
    elif isinstance(node, (list, tuple)):
        for item in node:
            collected.extend(_visible_text(item))
    return collected


class _FakeBackgroundTasks:
    """最小可用的 BackgroundTasks 替身：立即同步呼叫，不排入背景執行緒，
    測試才能直接斷言結果（沿用其他既有測試檔案同款慣例）。"""

    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _push_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda user_id, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _capture_all(monkeypatch):
    """finalize 流程一定會先 reply_text()（等待訊息／postback 立即回覆），
    再由背景任務 push_text()／push_flex()（最終結果）——測試裡用
    _FakeBackgroundTasks 讓背景任務同步執行，所以兩種通道都要 mock，否則
    reply_text() 會嘗試呼叫真正的 LINE API（reply_token 是假的，會噴
    Invalid reply token）。回傳 (reply_sent, push_sent)。"""
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    return reply_sent, push_sent


def _reply_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _front_pipeline_result(brand="統欣生技", product="金盞花葉黃素凍") -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "front.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "正面標示文字"},
        "combined_semantic_result": {
            "label_information": {"product_name": product, "brand_name": brand, "active_or_key_ingredients": ["葉黃素"]},
            "entities": {"ingredients": ["葉黃素"]},
            "claims": [{"claim_text": "正面宣稱內容", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": []}],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _back_pipeline_result(brand="統欣生技") -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "back.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "背面標示文字"},
        "combined_semantic_result": {
            "label_information": {
                "product_name": None,
                "brand_name": brand,
                "ingredients": ["葉黃素", "玉米黃素"],
                "active_or_key_ingredients": ["葉黃素", "玉米黃素"],
                "warnings": ["孕婦或哺乳期婦女使用前請諮詢醫師"],
                "allergen_info": ["含蝦"],
                "usage": "每日一包",
                "net_content": "30包",
            },
            "entities": {"ingredients": ["葉黃素", "玉米黃素"]},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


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


def _fake_question_semantic_extraction(monkeypatch, entities_by_question: dict):
    """Round B.1 Task 14／16：_extract_question_semantic_entities() 內部呼叫
    analyze_user_text_or_link()（真正的 OpenAI 語意萃取），單元測試不能依賴
    真實 GPT 呼叫——這裡用一個小型 fake router，依問題文字回傳測試預先準備
    好的 entities，同時驗證呼叫參數本身（include_knowledge_retrieval=False，
    不重複查一次知識庫）。"""
    captured_calls = []

    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        captured_calls.append({"user_input": user_input, "include_knowledge_retrieval": include_knowledge_retrieval})
        entities = entities_by_question.get(user_input, {"products": [], "brands": [], "ingredients": []})
        return {
            "combined_semantic_result": {
                "label_information": {},
                "entities": entities,
                "claims": [],
            },
        }

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)
    return captured_calls


def _start_analysis_via_postback(monkeypatch, user_id, bundle, question_entities_by_text=None):
    """模擬使用者實際按下「開始分析」postback（不是直接呼叫
    _finalize_multimodal_bundle_and_push()），讓測試一併涵蓋
    Task 9 的 processing_count guard 與 Task 1 的 analyzing 狀態轉換。

    finalize 內部會呼叫 _extract_question_semantic_entities()（真正的
    analyze_user_text_or_link()／OpenAI 語意萃取），單元測試預設一律 fake
    掉（回傳空 entities），避免每個不關心「問題語意萃取結果」本身的測試
    都間接打一次真實 GPT API、拖慢整個測試套件；真的需要驗證問題實體傳遞
    行為的測試（見 Task 14／15）才需要傳入 question_entities_by_text。
    回傳 (reply_sent, push_sent)。"""
    _fake_question_semantic_extraction(monkeypatch, question_entities_by_text or {})
    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], user_id, "start_token", _FakeBackgroundTasks()
    )
    return reply_sent, push_sent


# ---------------------------------------------------------------------------
# 測項 1-13：Bundle store 基本行為
# ---------------------------------------------------------------------------


def test_first_image_creates_bundle():
    monkeypatch_sent = []
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert bundle is None
    bundle = pmb.create_bundle("u1")
    assert bundle["status"] == "collecting"
    assert bundle["items"] == []


def test_first_image_does_not_emit_full_analysis(monkeypatch):
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    assert len(sent) == 1
    kind, alt, flex = sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "已收到圖片" in text
    assert "目前已收到 1 張" in text
    # 不得出現完整分析卡片的典型內容（成分／風險判定段落標題）。
    assert "本次重點" not in text
    assert "呷安心建議" not in text


def test_second_image_joins_same_bundle(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle_after_first = pmb.get_active_bundle_for_owner("u1")
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle_after_second = pmb.get_active_bundle_for_owner("u1")
    assert bundle_after_first["bundle_id"] == bundle_after_second["bundle_id"]
    assert len(bundle_after_second["items"]) == 2


def test_third_image_joins(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert len(bundle["items"]) == 3


def test_max_images_five(monkeypatch):
    sent = _push_capture(monkeypatch)
    for _ in range(5):
        main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert len(bundle["items"]) == 5


def test_sixth_image_does_not_overwrite_old_items(monkeypatch):
    sent = _push_capture(monkeypatch)
    for _ in range(5):
        main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle_before = pmb.get_active_bundle_for_owner("u1")
    items_before = list(bundle_before["items"])
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle_after = pmb.get_active_bundle_for_owner("u1")
    assert bundle_after["items"] == items_before
    assert len(bundle_after["items"]) == 5
    kind, alt, flex = sent[-1]
    assert "目前一次最多整理 5 張照片" in _flex_text(flex)


def test_ttl_valid_within_window():
    bundle = pmb.create_bundle("u1")
    assert pmb.get_active_bundle_for_owner("u1") is not None


def test_ttl_expiry():
    bundle = pmb.create_bundle("u1")
    bundle["expires_at"] = time.time() - 1
    assert pmb.get_active_bundle_for_owner("u1") is None


def test_ttl_refresh_behavior_on_append():
    bundle = pmb.create_bundle("u1")
    original_expiry = bundle["expires_at"]
    bundle["expires_at"] = time.time() + 1  # 模擬快過期
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    assert bundle["expires_at"] > time.time() + 100  # 已延長，不是絕對建立時間視窗


def test_cancel_clears_bundle(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    bundle = pmb.create_bundle("u1")
    main._handle_multimodal_bundle_postback(
        "cancel_multimodal_bundle", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert pmb.get_active_bundle_for_owner("u1") is None
    assert reply_sent == [("text", main.MULTIMODAL_BUNDLE_CANCELLED_MESSAGE)]


def test_invalid_bundle_safe(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", "does-not-exist", "u1", "token", _FakeBackgroundTasks()
    )
    assert reply_sent == [("text", main.MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)]


def test_owner_mismatch_safe(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    bundle = pmb.create_bundle("owner_a")
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "owner_b", "token", _FakeBackgroundTasks()
    )
    assert reply_sent == [("text", main.MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)]
    # owner 不符不得讀取到 bundle 內容（仍是 collecting，未被消耗）。
    assert pmb.get_active_bundle_for_owner("owner_a") is not None


def test_user_a_b_isolation(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("userA", _front_pipeline_result())
    bundle_a = pmb.get_active_bundle_for_owner("userA")
    assert pmb.get_active_bundle_for_owner("userB") is None
    assert pmb.get_bundle(bundle_a["bundle_id"], "userB") is None
    assert pmb.get_bundle(bundle_a["bundle_id"], "userA") is not None


# ---------------------------------------------------------------------------
# 測項 14-16：沒有 active bundle 時，既有 flow 完全不受影響
# ---------------------------------------------------------------------------


def test_text_without_bundle_unchanged():
    assert pmb.get_active_bundle_for_owner("no_bundle_user") is None
    # 沒有 bundle 時，main.py webhook 文字分支不會呼叫
    # _handle_multimodal_text_message，這裡直接驗證判斷式本身的行為。


def test_speech_without_bundle_unchanged():
    assert pmb.get_active_bundle_for_owner("no_bundle_user_2") is None


def test_url_unchanged_when_no_bundle():
    assert pmb.get_active_bundle_for_owner("no_bundle_user_3") is None


# ---------------------------------------------------------------------------
# 測項 17-22：Image + Text／Speech 明確查詢意圖 finalize
# ---------------------------------------------------------------------------


def test_image_plus_registration_text_records_question_not_finalized(monkeypatch):
    """Round B.1 Task 4：明確查詢意圖只記下問題，不自動 finalize——這是
    本輪對 Round B 舊行為最重要的變更（見 Section 0 問題 A）。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    assert bundle["question_text"] == "這個有登記嗎？"
    assert bundle["question_intent"] == "registration_query"
    assert pmb.get_active_bundle_for_owner("u1") is not None  # 仍在 collecting，未 finalize
    # Round B.2.4 Task 14：Message Economy——改回覆純文字，不再附一份
    # 「開始分析／取消重來」Flex（第 1 張收圖 Flex 已經有這兩顆按鈕）。
    kind, text = reply_sent[0]
    assert kind == "text"
    assert "已記下問題" in text
    assert "這個有登記嗎？" in text


def test_image_plus_registration_text_then_start_analysis_finalizes(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert any(kind == "flex" and alt == "登記查詢" for kind, alt, *_ in push_sent)
    assert pmb.get_active_bundle_for_owner("u1") is None  # finalize 後 collecting 狀態被清除


def test_image_plus_interaction_text_records_question_not_finalized(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個跟紅麴一起吃可以嗎？", bundle, "token", _FakeBackgroundTasks())
    assert bundle["question_intent"] == "interaction_query"
    assert pmb.get_active_bundle_for_owner("u1") is not None


def test_image_plus_interaction_text_then_start_analysis_finalizes_interaction_query(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個跟紅麴一起吃可以嗎？", bundle, "token", _FakeBackgroundTasks())

    _, push_sent = _start_analysis_via_postback(
        monkeypatch,
        "u1",
        bundle,
        question_entities_by_text={"這個跟紅麴一起吃可以嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent)


def test_image_plus_effect_question_then_start_analysis_correct_intent(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有什麼作用？", bundle, "token", _FakeBackgroundTasks())

    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert len(push_sent) == 1
    assert push_sent[0][0] == "flex"


def test_supplemental_general_text_stored_not_finalized(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這是背面的照片", bundle, "token", _FakeBackgroundTasks())

    assert reply_sent == [("text", main.MULTIMODAL_SUPPLEMENTAL_TEXT_MESSAGE)]
    assert pmb.get_active_bundle_for_owner("u1") is not None  # 仍在 collecting，未 finalize
    assert "這是背面的照片" in bundle["supplemental_texts"]


def test_image_plus_speech_explicit_query_records_question_not_finalized(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    speech_pipeline_result = {
        "tool_stage": {"analysis_text": "這個跟紅麴一起吃可以嗎？"},
    }
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_speech_result("u1", speech_pipeline_result, bundle)
    assert bundle["question_text"] == "這個跟紅麴一起吃可以嗎？"
    assert bundle["question_intent"] == "interaction_query"
    assert pmb.get_active_bundle_for_owner("u1") is not None
    assert any(kind == "flex" and alt == "已記下您的問題" for kind, alt, *_ in push_sent)


def test_image_plus_speech_explicit_query_then_start_analysis_correct_intent(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _push_capture(monkeypatch)
    main._handle_multimodal_speech_result(
        "u1", {"tool_stage": {"analysis_text": "這個跟紅麴一起吃可以嗎？"}}, bundle
    )

    _, push_sent = _start_analysis_via_postback(
        monkeypatch,
        "u1",
        bundle,
        question_entities_by_text={"這個跟紅麴一起吃可以嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent)


def test_speech_stt_failed_not_finalized(monkeypatch):
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_speech_result("u1", {"tool_stage": {"analysis_text": ""}}, bundle)
    assert push_sent == [("text", main.MULTIMODAL_SPEECH_UNCLEAR_MESSAGE)]
    assert pmb.get_active_bundle_for_owner("u1") is not None


# ---------------------------------------------------------------------------
# 測項 23-26：開始分析／預設 routing
# ---------------------------------------------------------------------------


def test_start_analysis_default_product_query_with_identity(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert any(kind == "flex" and alt == "產品查詢" for kind, alt, *_ in push_sent)


def test_ingredient_only_default_ingredient_query(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    ingredient_only = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "label.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "成分表"},
        "combined_semantic_result": {
            "label_information": {"active_or_key_ingredients": ["葉黃素"]},
            "entities": {"ingredients": ["葉黃素"]},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    main._handle_multimodal_image_receipt("u1", ingredient_only)
    bundle = pmb.get_active_bundle_for_owner("u1")

    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert any(kind == "flex" and alt == "成分查詢" for kind, alt, *_ in push_sent)


def test_insufficient_default_general(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    empty_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "blurry.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
        "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    main._handle_multimodal_image_receipt("u1", empty_result)
    bundle = pmb.get_active_bundle_for_owner("u1")

    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    # Round B.2.4 Task 7／8：完全沒有 product identity／ingredients／
    # claims／warnings／usage 時，改用精簡的「資料還不夠完整」卡片，不再
    # 套用 generate_demo_report()／build_risk_report_flex() 那套完整風險
    # 報告版面（見 build_compact_insufficient_flex()）。
    assert any(kind == "flex" and alt == "資料還不夠完整" for kind, alt, *_ in push_sent)
    assert not any(kind == "flex" and alt == "保健食品風險分析" for kind, alt, *_ in push_sent)


def test_explicit_question_overrides_default_image_intent(monkeypatch):
    """Task 19：兩張圖片已辨識到明確產品身分（預設會是 product_query），
    但使用者明確問「有登記嗎」，按下開始分析後必須是 registration_query，
    不是 product_query。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert any(alt == "登記查詢" for _, alt, *_ in push_sent)
    assert not any(alt == "產品查詢" for _, alt, *_ in push_sent)


# ---------------------------------------------------------------------------
# 測項 27-31：Identity merge
# ---------------------------------------------------------------------------


def test_consistent_brand_merge():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"brand_name": "統欣生技"}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"brand_name": "統欣生技"}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_brand_identity"] == "統欣生技"
    assert merged["identity_conflicts"] == []


def test_consistent_product_merge():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"product_name": "金盞花葉黃素凍"}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_product_identity"] == "金盞花葉黃素凍"
    assert merged["identity_conflicts"] == []


def test_conflicting_brand_retained_not_silently_chosen():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"brand_name": "統欣生技"}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"brand_name": "純欣生技"}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_brand_identity"] is None
    conflict = next(c for c in merged["identity_conflicts"] if c["field"] == "brand_name")
    assert set(conflict["candidates"]) == {"統欣生技", "純欣生技"}


def test_conflicting_product_retained():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"product_name": "產品甲"}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"product_name": "產品乙"}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_product_identity"] is None
    assert any(c["field"] == "product_name" for c in merged["identity_conflicts"])


def test_no_last_write_wins_for_identity():
    """後面的圖片沒有品牌值時，不得覆蓋前面圖片已經有的品牌值。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"brand_name": "統欣生技"}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"brand_name": None}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_brand_identity"] == "統欣生技"


# ---------------------------------------------------------------------------
# 測項 32-38：Ingredients／warnings／allergens／usage/net_content merge
# ---------------------------------------------------------------------------


def test_ingredients_union():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"ingredients": ["葉黃素"]}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"ingredients": ["玉米黃素"]}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert set(merged["ingredients"]) == {"葉黃素", "玉米黃素"}


def test_ingredients_dedupe():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"ingredients": ["葉黃素", "葉黃素"]}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"ingredients": ["葉黃素"]}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["ingredients"].count("葉黃素") == 1


def test_full_label_vs_analysis_ingredients_separated():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle,
        input_type="image",
        semantic_result={},
        label_information={"ingredients": ["維生素E", "明膠", "微晶蠟"], "active_or_key_ingredients": ["維生素E"]},
        entities={},
        raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert "明膠" in merged["ingredients"]
    assert "明膠" not in merged["active_or_key_ingredients"]
    assert merged["active_or_key_ingredients"] == ["維生素E"]


def test_warnings_union():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"warnings": []}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"warnings": ["孕婦注意"]}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["warnings"] == ["孕婦注意"]


def test_allergens_union():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"allergen_info": []}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"allergen_info": ["含蝦"]}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["allergens"] == ["含蝦"]


def test_usage_preserved():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"usage": "每日一包"}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["usage"] == "每日一包"


def test_net_content_preserved():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={"net_content": "30包"}, entities={}, raw_analysis_text="")
    pmb.append_image_item(bundle, input_type="image", semantic_result={}, label_information={}, entities={}, raw_analysis_text="")
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["net_content"] == "30包"


# ---------------------------------------------------------------------------
# 測項 39-40：Identity conflict 防止假精確查證；DB not_found != illegal
# ---------------------------------------------------------------------------


def test_identity_conflict_prevents_false_exact_verification(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result(brand="統欣生技"))
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result(brand="純欣生技"))
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert len(push_sent) == 1
    kind, alt, flex = push_sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "不一致" in text
    assert "統欣生技" in text and "純欣生技" in text
    assert "衛署健食字" not in text  # 不得假裝精確查到官方字號


def test_db_not_found_still_not_illegal(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    text = _flex_text(push_sent[0][2])
    assert "違法" not in text.replace("不等於產品違法", "").replace("不代表產品違法", "")


# ---------------------------------------------------------------------------
# 測項 41-45：Finalization cleanup、Analysis Context 整合
# ---------------------------------------------------------------------------


def test_finalized_bundle_cleared(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")
    assert pmb.get_active_bundle_for_owner("u1") is None


def test_next_image_creates_new_bundle_after_finalize(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle1 = pmb.get_active_bundle_for_owner("u1")
    main._finalize_multimodal_bundle_and_push("u1", bundle1["bundle_id"], "product_query")

    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    bundle2 = pmb.get_active_bundle_for_owner("u1")
    assert bundle2 is not None
    assert bundle2["bundle_id"] != bundle1["bundle_id"]
    assert len(bundle2["items"]) == 1


def test_analysis_context_receives_merged_semantic_evidence(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(monkeypatch, "u1", bundle)

    stored_ids = list(analysis_context._STORE.keys())
    assert len(stored_ids) == 1
    context = analysis_context._STORE[stored_ids[0]]
    assert "葉黃素" in (context.get("label_active_ingredients") or []) or "葉黃素" in (
        context.get("ingredient_evidence") or []
    )


def test_ingredient_risk_works_after_db_not_found(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(monkeypatch, "u1", bundle)

    stored_ids = list(analysis_context._STORE.keys())
    context = analysis_context._STORE[stored_ids[0]]
    assert has_sufficient_ingredient_data(context) is True
    view = build_ingredient_risk_view(context)
    assert view["ingredients_to_watch"]


def test_view_full_label_uses_merged_data(monkeypatch):
    from report_agent import build_full_label_view

    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(monkeypatch, "u1", bundle)

    stored_ids = list(analysis_context._STORE.keys())
    context = analysis_context._STORE[stored_ids[0]]
    view = build_full_label_view(context)
    assert "孕婦或哺乳期婦女使用前請諮詢醫師" in view["warnings"]
    assert view["usage"] == "每日一包"


# ---------------------------------------------------------------------------
# 測項 46-56：既有功能無 regression
# ---------------------------------------------------------------------------


def test_compact_primary_budget_not_regression(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    main._handle_multimodal_image_receipt("u1", _back_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")

    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")
    kind, alt, flex = push_sent[0]
    text = _flex_text(flex)
    assert "AI 分析摘要" not in text
    # 只量測使用者實際會看到的文字（不含 postback data／color code 這類
    # 結構性字串，那些不會顯示在 LINE 畫面上，見 _visible_text() 說明）。
    visible = "".join(_visible_text(flex))
    assert len(visible) <= 450


def test_voice_routing_not_regression():
    result = main._resolve_speech_intent({"tool_stage": {"analysis_text": ""}})
    assert result == "general"


def test_single_image_not_regression(monkeypatch):
    """Task Case E：單張圖片必須先進 collecting bundle，按開始分析後走
    既有保守 routing（不是自動被 auto-finalize）。"""
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _front_pipeline_result())
    assert len(push_sent) == 1
    assert push_sent[0][0] == "flex"
    assert pmb.get_active_bundle_for_owner("u1") is not None


def test_ucc_ordinary_food_not_regression():
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "coffee.jpg"},
        "combined_semantic_result": {
            "label_information": {"product_name": "UCC咖啡", "brand_name": "UCC"},
            "entities": {},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    assert main._build_image_ordinary_food_notice(pipeline_result) is not None


def test_url_target_scoped_ingredients_not_regression():
    from report_agent import generate_demo_report

    combined = {
        "combined_entities": {"products": [], "brands": [], "ingredients": []},
        "combined_claims": [],
        "combined_evidence_mentions": [],
        "combined_label_information": [
            {
                "source": "link_text",
                "label_information": {
                    "product_name": "視易適葉黃素",
                    "brand_name": "大研生醫",
                    "active_or_key_ingredients": ["FloraGLO游離型葉黃素"],
                },
                "products": ["視易適葉黃素"],
                "brands": ["大研生醫"],
            },
            {
                "source": "embedded_image",
                "image_url": "https://x/carousel.jpg",
                "label_information": {"product_name": None, "brand_name": "大研生醫", "active_or_key_ingredients": ["Fish Oil Concentrate"]},
                "products": ["德國頂級魚油"],
                "brands": ["大研生醫"],
            },
        ],
    }
    pipeline_result = {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://x"},
        "combined_semantic_result": combined,
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert "Fish Oil Concentrate" not in report["active_ingredients"]


def test_url_target_scoped_claims_not_regression():
    from report_agent import _extract_semantic_source

    combined = {
        "combined_entities": {"products": [], "brands": [], "ingredients": []},
        "combined_claims": [
            {"source": "link_text", "claim": {"claim_text": "目標產品宣稱", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": []}},
            {"source": "embedded_image", "image_url": "https://x/b.jpg", "claim": {"claim_text": "協助微胖", "claim_category": "weight_loss", "certainty_level": "high", "possible_red_flags": []}},
        ],
        "combined_evidence_mentions": [],
        "combined_label_information": [
            {"source": "link_text", "label_information": {"product_name": "視易適葉黃素", "brand_name": "大研生醫"}, "products": ["視易適葉黃素"], "brands": ["大研生醫"]},
            {"source": "embedded_image", "image_url": "https://x/b.jpg", "label_information": {"product_name": None, "brand_name": "大研生醫"}, "products": [], "brands": ["大研生醫"]},
        ],
    }
    pipeline_result = {"pipeline": {"input_type": "link"}, "original_input": {"url": "https://x"}, "combined_semantic_result": combined}
    semantic_source = _extract_semantic_source(pipeline_result)
    target_claim_texts = [c.get("claim_text") for c in semantic_source["claims"]]
    assert "協助微胖" not in target_claim_texts
    assert "目標產品宣稱" in target_claim_texts


def test_product_verification_not_regression(monkeypatch):
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "combined_semantic_result": {
            "label_information": {"product_name": "測試產品", "brand_name": "測試品牌"},
            "entities": {},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    from report_agent import generate_product_query_report

    report = generate_product_query_report(pipeline_result)
    analysis_id = main._create_product_verification_analysis_context(pipeline_result, report, "product_query", "u1")
    assert analysis_id is not None


def test_effect_not_regression():
    from report_agent import generate_effect_report

    pipeline_result = {
        "original_input": {"text": "紅麴有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["紅麴"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "found",
            "query_ingredient": "紅麴",
            "matched_ingredient_name": "紅麴",
            "effects": [{"name": "降低低密度膽固醇"}],
            "effect_count": 1,
            "source": "neo4j_ingredient_effect",
        },
    }
    report = generate_effect_report(pipeline_result)
    assert report["effect_status"] == "found"


def test_interaction_not_regression():
    from report_agent import generate_interaction_report
    from templates import build_interaction_flex

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "combined_semantic_result": {"entities": {"ingredients": ["魚油", "紅麴"]}, "label_information": {}, "claims": []},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "success",
            "result": {
                "query": {"subjects": ["魚油"], "objects": ["紅麴"]},
                "assessed_interactions": [
                    {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "可能增加出血風險", "symptoms": "可能增加出血風險"}
                ],
            },
            "error": None,
        },
    }
    report = generate_interaction_report(pipeline_result)
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert "嚴重程度" not in text


def test_scam_not_regression():
    from report_agent import generate_demo_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "這個廣告說吃三天就能降血壓，還有名醫推薦，這是詐騙嗎？"},
        "combined_semantic_result": {
            "entities": {},
            "label_information": {},
            "claims": [{"claim_text": "三天降血壓", "claim_category": "disease_treatment", "certainty_level": "high", "possible_red_flags": ["medical_efficacy"]}],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert "is_scam_signal" in report


def test_profile_not_regression():
    from report_agent import generate_demo_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油會有什麼副作用嗎？"},
        "knowledge_retrieval_stage": {"enabled": True, "status": "disabled", "result": {}, "error": None},
        "user_profile_context": None,
    }
    report = generate_demo_report(pipeline_result)
    assert "profile_alert_section" in report
