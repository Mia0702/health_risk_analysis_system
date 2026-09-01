"""Professor Release Round — Rich Menu Integration Patch。

真實背景：LINE OA Rich Menu 已重新設計完成，其中「直接問問題」「語音詢問」
兩個入口是 OA Manager 設定的固定文字 action，會固定送出：

- 「我想詢問保健食品問題」
- 「我想使用語音詢問」

這兩則文字目前會被當成一般問題，走完整 classify_intent()／語意萃取／
Product Retrieval／Interaction Retrieval／Risk Analysis／LLM report
generation，答非所問又浪費資源。本輪只在文字訊息 routing 最前段加一個
非常窄的 exact-match guard（RICH_MENU_TEXT_ACTIONS／
_match_rich_menu_text_action()，見 main.py），回覆固定的使用說明文字，
不建立 Analysis Context、不清除 Recent Analysis Context、不影響 Pending
Multimodal Bundle 狀態，也完全不影響既有 text/image/voice/URL routing、
Pending Bundle、Recent Analysis follow-up、Product Verification、
Ingredient Effect、Interaction、Usage query、Scam/Claim、Profile、
Multi-image collection 等既有核心邏輯（全部未修改）。

「拍照查產品」「TFDA 官方資料查詢」兩個連結型入口完全由 OA Manager／LINE
client 端處理，本輪未新增任何 backend handler，也不需要測試。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from fastapi.testclient import TestClient

import analysis_context
import pending_multimodal_bundle as pmb
import main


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
    """監看一般分析流程的入口函式有沒有被呼叫，以及實際回覆內容。"""
    calls = {"classify_intent": 0, "analyze_user_text_or_link": 0, "run_ingredient_effect_retrieval": 0}
    replies: list[tuple[str, str]] = []

    def _fake_classify_intent(text):
        calls["classify_intent"] += 1
        return "general"

    def _fake_analyze(text, **kwargs):
        calls["analyze_user_text_or_link"] += 1
        return {"status": "success"}

    def _spy_reply_text(reply_token, text):
        replies.append(("text", text))

    def _spy_reply_flex(reply_token, alt, flex):
        replies.append(("flex", alt))

    monkeypatch.setattr(main, "classify_intent", _fake_classify_intent)
    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)
    monkeypatch.setattr(main, "reply_text", _spy_reply_text)
    monkeypatch.setattr(main, "reply_flex", _spy_reply_flex)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    return calls, replies


def _image_pipeline_result(*, brand=None, product=None, ingredients=None, raw_text=""):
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


# ---------------------------------------------------------------------------
# 1-2. 直接問問題 / 語音詢問：helper response，不進一般分析流程
# ---------------------------------------------------------------------------


def test_ask_question_entry_replies_helper_text_without_pipeline_calls(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "我想詢問保健食品問題")])

    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0
    assert len(replies) == 1
    kind, text = replies[0]
    assert kind == "text"
    assert "可以直接問我喔" in text
    assert "魚油可以跟紅麴一起吃嗎" in text
    # 不得顯示「正在分析」等待訊息。
    assert main.WAITING_MESSAGES["text"] not in text


def test_voice_entry_replies_helper_text_without_pipeline_calls(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "我想使用語音詢問")])

    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0
    assert len(replies) == 1
    kind, text = replies[0]
    assert kind == "text"
    assert "可以直接傳一段語音給我" in text
    assert main.WAITING_MESSAGES["text"] not in text


# ---------------------------------------------------------------------------
# 3-4. Pending Multimodal Bundle 相容性：不 finalize／不寫入 supplemental_texts
# ---------------------------------------------------------------------------


def test_ask_question_entry_does_not_mutate_collecting_bundle(monkeypatch):
    _patch_pipeline_spies(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(ingredients=["葉黃素"], raw_text="葉黃素 30 毫克"))
    bundle_before = pmb.get_active_bundle_for_owner("u1")
    assert bundle_before is not None
    item_count_before = len(bundle_before["items"])

    _post_callback(monkeypatch, [_text_event("u1", "我想詢問保健食品問題")])

    bundle_after = pmb.get_active_bundle_for_owner("u1")
    assert bundle_after is not None
    assert bundle_after["status"] == "collecting"
    assert len(bundle_after["items"]) == item_count_before
    assert bundle_after["question_text"] is None
    assert bundle_after["supplemental_texts"] == []


def test_voice_entry_does_not_mutate_collecting_bundle(monkeypatch):
    _patch_pipeline_spies(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(ingredients=["葉黃素"], raw_text="葉黃素 30 毫克"))
    bundle_before = pmb.get_active_bundle_for_owner("u1")
    item_count_before = len(bundle_before["items"])

    _post_callback(monkeypatch, [_text_event("u1", "我想使用語音詢問")])

    bundle_after = pmb.get_active_bundle_for_owner("u1")
    assert bundle_after is not None
    assert bundle_after["status"] == "collecting"
    assert len(bundle_after["items"]) == item_count_before
    assert bundle_after["question_text"] is None
    assert bundle_after["supplemental_texts"] == []


# ---------------------------------------------------------------------------
# 5-6. Recent Analysis Context 相容性：pointer 不被清除，後續追問仍正常
# ---------------------------------------------------------------------------


def test_rich_menu_helper_does_not_clear_recent_analysis_pointer(monkeypatch):
    _patch_pipeline_spies(monkeypatch)
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        intent="product_query",
        product_name="測試產品",
        verified_ingredients=["DHA"],
        ingredient_evidence=["DHA"],
        ingredient_evidence_source="official_record",
        interaction_warnings=[],
    )
    main._set_recent_analysis("u1", analysis_id)

    _post_callback(monkeypatch, [_text_event("u1", "我想詢問保健食品問題")])

    pointer = main.RECENT_ANALYSIS_BY_OWNER.get("u1")
    assert pointer is not None
    assert pointer["analysis_id"] == analysis_id


def test_follow_up_question_still_works_after_rich_menu_helper(monkeypatch):
    _patch_pipeline_spies(monkeypatch)
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        intent="product_query",
        product_name="測試產品",
        verified_ingredients=["DHA"],
        ingredient_evidence=["DHA"],
        ingredient_evidence_source="official_record",
        interaction_warnings=[],
    )
    main._set_recent_analysis("u1", analysis_id)

    _post_callback(monkeypatch, [_text_event("u1", "我想詢問保健食品問題")])
    # helper 訊息之後，Recent Analysis Context 必須仍然可用，讓真正的追問
    # 沿用同一筆分析結果，不需要使用者重新提供產品資訊。
    assert main._get_recent_analysis_context("u1") is not None


# ---------------------------------------------------------------------------
# 7-9. 真正的自然問句不受影響
# ---------------------------------------------------------------------------


def test_real_interaction_question_not_intercepted(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "魚油可以跟紅麴一起吃嗎？")])
    assert calls["classify_intent"] == 1
    # TestClient 會同步執行 background_tasks，確認一般文字分析流程（等待
    # 訊息＋背景語意萃取）確實正常被觸發，未被 Rich Menu guard 攔截。
    assert calls["analyze_user_text_or_link"] == 1
    assert any(text == main.WAITING_MESSAGES["text"] for kind, text in replies)


def test_real_effect_question_not_intercepted(monkeypatch):
    calls, replies = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("u1", "葉黃素有什麼作用？")])
    assert calls["classify_intent"] == 1
    assert any(text == main.WAITING_MESSAGES["text"] for kind, text in replies)


def test_real_usage_question_not_intercepted(monkeypatch):
    """「這個怎麼吃」不得被 Rich Menu exact-match guard 攔截（本測項的
    原始目的）。Round B.3.1 之後，這句話在完全沒有 active bundle／Recent
    Analysis Context 時，改由 Query-First Pending（Task 9）承接——「這個」
    是指示代名詞，沒有任何已知產品可以指涉，系統改記下問題、等使用者
    傳照片或產品名稱，而不是直接送進一定會是「資訊不足」的完整分析
    流程，這是本輪刻意的新行為（見 ticket Section 9 明確範例），不是
    Rich Menu guard 誤攔截。
    """
    calls, replies = _patch_pipeline_spies(monkeypatch)
    assert main._match_rich_menu_text_action("這個怎麼吃") is None
    _post_callback(monkeypatch, [_text_event("u1", "這個怎麼吃")])
    assert calls["classify_intent"] == 1
    assert any("記下" in text for kind, text in replies)
    pending = main._get_pending_contextual_questions("u1")
    assert pending is not None
    assert len(pending["questions"]) == 1


# ---------------------------------------------------------------------------
# 10. Exact-match 邊界：相似但不同的自然句子不得被誤攔截
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "我想問魚油",
        "我想詢問魚油和紅麴",
        "我想使用語音問魚油",
        "魚油可以嗎",
        "這個怎麼吃",
        "這個跟紅麴呢",
        "葉黃素有什麼作用",
        "我想詢問保健食品問題喔",  # 多字：不是完全相符
        " 我想詢問保健食品問題 ",  # 前後空白：strip 後仍相符，另外驗證
    ],
)
def test_similar_natural_sentences_are_not_fuzzy_matched(text):
    if text.strip() == "我想詢問保健食品問題":
        # 前後空白屬於允許的 strip whitespace，仍應視為相符。
        assert main._match_rich_menu_text_action(text) is not None
    else:
        assert main._match_rich_menu_text_action(text) is None


def test_exact_rich_menu_payloads_are_matched():
    assert main._match_rich_menu_text_action("我想詢問保健食品問題") == main.RICH_MENU_TEXT_ACTIONS["我想詢問保健食品問題"]
    assert main._match_rich_menu_text_action("我想使用語音詢問") == main.RICH_MENU_TEXT_ACTIONS["我想使用語音詢問"]


def test_rich_menu_guard_source_does_not_reference_pipeline_entry_points():
    """靜態確認 guard 本身（純字典查找）完全不引用一般分析流程的任何入口
    函式，避免未來有人不小心把重邏輯塞進這個應該維持極簡的 helper。
    """
    import inspect

    source = inspect.getsource(main._match_rich_menu_text_action)
    for forbidden in ("classify_intent", "analyze_user_text_or_link", "run_product_retrieval", "run_knowledge_retrieval", "run_ingredient_effect_retrieval"):
        assert forbidden not in source
