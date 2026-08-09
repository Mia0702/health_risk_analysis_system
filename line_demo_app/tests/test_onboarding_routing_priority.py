"""P0 迴歸測試：個人化安全設定 onboarding 被一般風險分析流程中斷的問題。

真實透過 FastAPI TestClient 呼叫 /callback（不繞過 main.py 的事件分派邏輯），
monkeypatch LINE webhook parser 回傳假事件、monkeypatch profile_repo 與一般
分析流程的入口函式，驗證：

- onboarding 進行中時，一般分析流程（classify_intent／
  analyze_user_text_or_link／等待訊息／風險 Flex）完全不會被呼叫。
- 只有真正結束 onboarding（not_started／completed／skipped／查無 profile／
  deleted_at 非空）後，新的一則查詢才會進入一般分析流程。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import main
import user_profile_repository as profile_repo


def _text_event(user_id: str, text: str):
    return SimpleNamespace(
        type="message",
        reply_token="reply-token-1",
        source=SimpleNamespace(user_id=user_id),
        message=SimpleNamespace(type="text", text=text),
    )


def _post_callback(monkeypatch, events: list) -> None:
    monkeypatch.setattr(main.parser, "parse", lambda body, sig: events)
    client = TestClient(main.app)
    response = client.post("/callback", content=b"{}", headers={"X-Line-Signature": "sig"})
    assert response.status_code == 200


def _patch_no_op_reply(monkeypatch):
    monkeypatch.setattr(main, "reply_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "reply_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)


def _patch_pipeline_spies(monkeypatch) -> dict:
    calls = {"classify_intent": 0, "analyze_user_text_or_link": 0, "waiting_message_sent": False, "risk_flex_built": False}

    def _fake_classify_intent(text):
        calls["classify_intent"] += 1
        return "general"

    def _fake_analyze(text, **kwargs):
        calls["analyze_user_text_or_link"] += 1
        return {"status": "success"}

    original_reply_text = main.reply_text

    def _spy_reply_text(reply_token, text):
        if text == main.WAITING_MESSAGES["text"]:
            calls["waiting_message_sent"] = True

    monkeypatch.setattr(main, "classify_intent", _fake_classify_intent)
    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)
    monkeypatch.setattr(main, "reply_text", _spy_reply_text)
    monkeypatch.setattr(main, "reply_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    return calls


# ---------------------------------------------------------------------------
# A. 真實路由優先權（測項 2～5）
# ---------------------------------------------------------------------------


def test_onboarding_reply_mu_does_not_call_intent_classifier_or_pipeline(monkeypatch):
    """測項 2／3：onboarding 進行中回答「無」時，不得呼叫 classify_intent
    或 analyze_user_text_or_link（一般 AI 分析流程完全不得執行）。
    """
    monkeypatch.setattr(
        profile_repo,
        "get_profile",
        lambda user_id: {"onboarding_status": "in_progress", "onboarding_step": "current_supplements", "deleted_at": None},
    )
    monkeypatch.setattr(profile_repo, "update_draft_step", lambda user_id, step, values: {
        "onboarding_step": "chronic_conditions", "draft_profile": {"current_supplements": []}
    })
    calls = _patch_pipeline_spies(monkeypatch)

    _post_callback(monkeypatch, [_text_event("U_p0", "無")])

    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0


def test_onboarding_reply_mu_does_not_send_waiting_message(monkeypatch):
    """測項 4：onboarding 進行中回答「無」時，不得送出「正在分析」等待訊息。"""
    monkeypatch.setattr(
        profile_repo,
        "get_profile",
        lambda user_id: {"onboarding_status": "in_progress", "onboarding_step": "current_supplements", "deleted_at": None},
    )
    monkeypatch.setattr(profile_repo, "update_draft_step", lambda user_id, step, values: {
        "onboarding_step": "chronic_conditions", "draft_profile": {"current_supplements": []}
    })
    calls = _patch_pipeline_spies(monkeypatch)

    _post_callback(monkeypatch, [_text_event("U_p0", "無")])

    assert calls["waiting_message_sent"] is False


def test_onboarding_reply_mu_does_not_build_risk_flex(monkeypatch):
    """測項 5：onboarding 進行中回答「無」時，不得建立風險分析 Flex（也就是
    不得呼叫 _build_outgoing_message／report_fn／flex_fn）。
    """
    monkeypatch.setattr(
        profile_repo,
        "get_profile",
        lambda user_id: {"onboarding_status": "in_progress", "onboarding_step": "current_supplements", "deleted_at": None},
    )
    monkeypatch.setattr(profile_repo, "update_draft_step", lambda user_id, step, values: {
        "onboarding_step": "chronic_conditions", "draft_profile": {"current_supplements": []}
    })

    def _fail_if_called(*args, **kwargs):
        raise AssertionError("一般分析報告產生流程不應該在 onboarding 進行中被呼叫")

    monkeypatch.setattr(main, "_build_outgoing_message", _fail_if_called)
    _patch_no_op_reply(monkeypatch)

    _post_callback(monkeypatch, [_text_event("U_p0", "無")])


def test_normal_text_query_still_reaches_pipeline_when_not_onboarding(monkeypatch):
    """回歸：不在 onboarding 中的一般查詢，仍必須正常進入 classify_intent／
    分析流程（確認本輪修正沒有連帶把一般查詢也攔截掉）。
    """
    monkeypatch.setattr(profile_repo, "get_profile", lambda user_id: None)
    calls = _patch_pipeline_spies(monkeypatch)

    _post_callback(monkeypatch, [_text_event("U_normal", "魚油有哪些注意事項？")])

    assert calls["classify_intent"] == 1
    assert calls["waiting_message_sent"] is True


# ---------------------------------------------------------------------------
# A. 第 1～5 題依序推進（測項 6～10）
# ---------------------------------------------------------------------------


def test_step_progression_through_all_five_questions(monkeypatch):
    """測項 6～10：五題依序回答，每次都推進到下一題，最後一題後顯示確認摘要。"""
    _patch_no_op_reply(monkeypatch)
    monkeypatch.setattr(profile_repo, "get_profile", lambda user_id: {
        "onboarding_status": "in_progress", "onboarding_step": "current_supplements", "deleted_at": None
    })

    seen_steps = []

    def _fake_update_draft_step(user_id, step, values):
        seen_steps.append(step)
        idx = profile_repo.ONBOARDING_STEPS.index(step)
        next_step = profile_repo.ONBOARDING_STEPS[idx + 1] if idx + 1 < len(profile_repo.ONBOARDING_STEPS) else "confirmation"
        return {"onboarding_step": next_step, "draft_profile": {}}

    monkeypatch.setattr(profile_repo, "update_draft_step", _fake_update_draft_step)

    replies = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: replies.append(("flex", alt)))

    current_step = profile_repo.ONBOARDING_STEPS[0]
    for answer in ["無", "高血壓", "魚類", "無", "低鈉飲食"]:
        main._handle_onboarding_text_input("U_steps", answer, {"onboarding_step": current_step}, "reply-x")
        current_step = seen_steps[-1]
        idx = profile_repo.ONBOARDING_STEPS.index(current_step)
        current_step = (
            profile_repo.ONBOARDING_STEPS[idx + 1] if idx + 1 < len(profile_repo.ONBOARDING_STEPS) else "confirmation"
        )

    assert seen_steps == profile_repo.ONBOARDING_STEPS[:5]
    assert replies[-1] == ("flex", "確認個人化設定")


# ---------------------------------------------------------------------------
# C. 控制命令（測項 20～24）
# ---------------------------------------------------------------------------


def test_profile_cancel_postback_does_not_reach_pipeline(monkeypatch):
    """測項 20：profile:cancel 不進入一般分析。"""
    monkeypatch.setattr(profile_repo, "cancel_onboarding", lambda user_id: {"onboarding_status": "not_started"})
    calls = _patch_pipeline_spies(monkeypatch)

    event = SimpleNamespace(
        type="postback",
        reply_token="reply-tok",
        source=SimpleNamespace(user_id="U_cancel"),
        postback=SimpleNamespace(data="profile:cancel"),
    )
    _post_callback(monkeypatch, [event])

    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0


def test_profile_skip_postback_does_not_reach_pipeline(monkeypatch):
    """測項 21：profile:skip 不進入一般分析。"""
    monkeypatch.setattr(profile_repo, "skip_onboarding", lambda user_id: {"onboarding_status": "skipped"})
    calls = _patch_pipeline_spies(monkeypatch)

    event = SimpleNamespace(
        type="postback",
        reply_token="reply-tok",
        source=SimpleNamespace(user_id="U_skip"),
        postback=SimpleNamespace(data="profile:skip"),
    )
    _post_callback(monkeypatch, [event])

    assert calls["classify_intent"] == 0


def test_cancel_text_command_does_not_reach_pipeline(monkeypatch):
    """測項 22：「取消設定」文字命令不進入一般分析。"""
    monkeypatch.setattr(profile_repo, "cancel_onboarding", lambda user_id: {"onboarding_status": "not_started"})
    calls = _patch_pipeline_spies(monkeypatch)

    _post_callback(monkeypatch, [_text_event("U_cancel_text", "取消設定")])

    assert calls["classify_intent"] == 0
    assert calls["analyze_user_text_or_link"] == 0


def test_get_profile_failure_falls_back_to_normal_query(monkeypatch):
    """get_profile 查詢失敗（例如資料庫暫時不可用）時，因為無法判斷使用者
    是否在 onboarding 中，必須安全降級為一般查詢，不得整個卡住不回應。
    """
    def _raise(user_id):
        raise RuntimeError("simulated outage")

    monkeypatch.setattr(profile_repo, "get_profile", _raise)
    calls = _patch_pipeline_spies(monkeypatch)

    _post_callback(monkeypatch, [_text_event("U_db_down", "魚油有哪些注意事項？")])

    assert calls["classify_intent"] == 1


def test_update_draft_step_failure_does_not_fall_back_to_pipeline(monkeypatch):
    """測項 24：repository 更新失敗（update_draft_step 回傳 None）時，不得
    把使用者的問卷回答繼續送進一般分析，必須顯示降級訊息並結束。
    """
    monkeypatch.setattr(profile_repo, "get_profile", lambda user_id: {
        "onboarding_status": "in_progress", "onboarding_step": "current_supplements", "deleted_at": None
    })
    monkeypatch.setattr(profile_repo, "update_draft_step", lambda user_id, step, values: None)
    calls = _patch_pipeline_spies(monkeypatch)

    replies = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(text))

    _post_callback(monkeypatch, [_text_event("U_write_fail", "無")])

    assert calls["classify_intent"] == 0
    assert any("目前暫時無法讀取或儲存個人化設定" in text for text in replies)


# ---------------------------------------------------------------------------
# E. Profile 套用狀態（測項 29～31）
# ---------------------------------------------------------------------------


def test_not_started_profile_allows_normal_query(monkeypatch):
    monkeypatch.setattr(profile_repo, "get_profile", lambda user_id: {"onboarding_status": "not_started", "deleted_at": None})
    calls = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("U_ns", "魚油有哪些注意事項？")])
    assert calls["classify_intent"] == 1


def test_completed_profile_allows_normal_query(monkeypatch):
    monkeypatch.setattr(profile_repo, "get_profile", lambda user_id: {"onboarding_status": "completed", "deleted_at": None})
    calls = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("U_completed", "魚油有哪些注意事項？")])
    assert calls["classify_intent"] == 1


def test_skipped_profile_allows_normal_query(monkeypatch):
    monkeypatch.setattr(profile_repo, "get_profile", lambda user_id: {"onboarding_status": "skipped", "deleted_at": None})
    calls = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("U_skipped", "魚油有哪些注意事項？")])
    assert calls["classify_intent"] == 1


def test_deleted_profile_with_stale_in_progress_status_allows_normal_query(monkeypatch):
    """deleted_at 非空時，即使 onboarding_status 欄位剛好還殘留 "in_progress"
    的舊資料，也必須視為不在 onboarding 中。
    """
    monkeypatch.setattr(
        profile_repo,
        "get_profile",
        lambda user_id: {"onboarding_status": "in_progress", "onboarding_step": "allergies", "deleted_at": "2026-08-05T00:00:00+00:00"},
    )
    calls = _patch_pipeline_spies(monkeypatch)
    _post_callback(monkeypatch, [_text_event("U_deleted", "魚油有哪些注意事項？")])
    assert calls["classify_intent"] == 1
