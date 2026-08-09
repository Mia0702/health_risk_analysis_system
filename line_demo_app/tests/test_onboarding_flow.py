"""測試 LINE 個人化安全設定檔 MVP 的流程控制（main.py）：
follow event 歡迎流程、五步驟設定流程攔截與推進、取消／重新填寫、
個人化設定選單（查看／修改／刪除）。

這裡直接呼叫 main.py 的處理函式並監控（monkeypatch）
user_profile_repository／line_utils 的呼叫，不需要真的建立 FastAPI
TestClient 或組出完整的 LINE 簽章請求。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

import main
import user_profile_repository as profile_repo


class _Recorder:
    def __init__(self):
        self.replied_texts: list[tuple[str, str]] = []
        self.replied_flex: list[tuple[str, str, dict]] = []

    def reply_text(self, reply_token, text):
        self.replied_texts.append((reply_token, text))

    def reply_flex(self, reply_token, alt_text, flex_content):
        self.replied_flex.append((reply_token, alt_text, flex_content))


def _patch_reply(monkeypatch) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(main, "reply_text", recorder.reply_text)
    monkeypatch.setattr(main, "reply_flex", recorder.reply_flex)
    return recorder


# ---------------------------------------------------------------------------
# 測項 11：follow event 顯示開始／略過
# ---------------------------------------------------------------------------


def test_follow_event_shows_onboarding_intro(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    event = SimpleNamespace(reply_token="reply-1", source=SimpleNamespace(user_id="U_follow"))

    main._handle_follow_event(event)

    assert len(recorder.replied_flex) == 1
    reply_token, alt_text, flex_content = recorder.replied_flex[0]
    assert reply_token == "reply-1"
    assert flex_content["header"]["contents"][0]["text"] == "建立個人化安全設定"
    button_data = [
        content["action"]["data"]
        for content in flex_content["body"]["contents"]
        if content.get("type") == "button"
    ]
    assert "profile:start" in button_data
    assert "profile:skip" in button_data


# ---------------------------------------------------------------------------
# 測項 12：未開始 onboarding 的普通文字不被攔截
# ---------------------------------------------------------------------------


def test_normal_text_is_not_intercepted_when_not_onboarding():
    assert main._is_onboarding_in_progress(None) is False
    assert main._is_onboarding_in_progress({"onboarding_status": "not_started"}) is False
    assert main._is_onboarding_in_progress({"onboarding_status": "completed"}) is False


def test_onboarding_in_progress_is_detected():
    assert main._is_onboarding_in_progress({"onboarding_status": "in_progress"}) is True


# ---------------------------------------------------------------------------
# 測項 13：onboarding 中的回答進入正確步驟
# ---------------------------------------------------------------------------


def test_onboarding_answer_advances_to_next_step(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    captured = {}

    def _fake_update_draft_step(user_id, step, values):
        captured["step"] = step
        captured["values"] = values
        return {"onboarding_step": "chronic_conditions", "draft_profile": {step: values}}

    monkeypatch.setattr(profile_repo, "update_draft_step", _fake_update_draft_step)

    main._handle_onboarding_text_input(
        "U1", "紅麴、葉黃素", {"onboarding_step": "current_supplements"}, "reply-2"
    )

    assert captured["step"] == "current_supplements"
    assert captured["values"] == ["紅麴", "葉黃素"]
    assert recorder.replied_texts[0][1] == main.ONBOARDING_STEP_QUESTIONS["chronic_conditions"]


def test_onboarding_last_step_shows_confirmation_flex(monkeypatch):
    recorder = _patch_reply(monkeypatch)

    def _fake_update_draft_step(user_id, step, values):
        return {"onboarding_step": "confirmation", "draft_profile": {"medication_or_diet_notes": values}}

    monkeypatch.setattr(profile_repo, "update_draft_step", _fake_update_draft_step)

    main._handle_onboarding_text_input(
        "U1", "低鈉飲食", {"onboarding_step": "medication_or_diet_notes"}, "reply-3"
    )

    assert len(recorder.replied_flex) == 1
    assert recorder.replied_flex[0][1] == "確認個人化設定"


# ---------------------------------------------------------------------------
# 測項 14：取消後恢復普通查詢
# ---------------------------------------------------------------------------


def test_cancel_command_resets_onboarding_status(monkeypatch):
    """「取消設定」是全域控制命令，由 _handle_profile_global_command() 處理
    （呼叫端在 callback() 裡比 onboarding 問卷回答判斷更早執行這個檢查），
    呼叫 cancel_onboarding()（不是 skip_onboarding()——取消不代表略過）。
    """
    recorder = _patch_reply(monkeypatch)
    captured = {}
    monkeypatch.setattr(profile_repo, "cancel_onboarding", lambda user_id: captured.setdefault("called", user_id) or {"onboarding_status": "not_started"})

    handled = main._handle_profile_global_command("U1", "取消設定", "reply-4")

    assert handled is True
    assert captured["called"] == "U1"
    assert "已取消本次設定" in recorder.replied_texts[0][1]


def test_restart_command_clears_draft_and_restarts(monkeypatch):
    """「重新填寫」是全域控制命令，呼叫 restart_onboarding()。"""
    recorder = _patch_reply(monkeypatch)
    captured = {}
    monkeypatch.setattr(profile_repo, "restart_onboarding", lambda user_id: captured.setdefault("called", user_id) or {"onboarding_status": "in_progress"})

    handled = main._handle_profile_global_command("U1", "重新填寫", "reply-5")

    assert handled is True
    assert captured["called"] == "U1"
    assert recorder.replied_texts[0][1] == main.ONBOARDING_STEP_QUESTIONS[profile_repo.ONBOARDING_STEPS[0]]


def test_global_command_not_handled_for_normal_text():
    """普通問卷回答（例如「高血壓」）不得被全域控制命令攔截，
    handle_profile_global_command 必須回傳 False，讓呼叫端繼續往下處理。
    """
    assert main._handle_profile_global_command("U1", "高血壓", "reply-x") is False
    assert main._handle_profile_global_command("U1", "魚類", "reply-x") is False
    assert main._handle_profile_global_command("U1", "無", "reply-x") is False


# ---------------------------------------------------------------------------
# 測項 15：只有確認儲存才套用正式 profile
# ---------------------------------------------------------------------------


def test_only_confirm_action_completes_profile(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    completed = {}
    monkeypatch.setattr(profile_repo, "complete_profile", lambda user_id: completed.setdefault("called", True) or {"onboarding_status": "completed"})

    main._handle_profile_action("confirm", "U1", "reply-6")

    assert completed.get("called") is True
    assert "個人化安全設定已完成" in recorder.replied_texts[0][1]
    assert "現在可以開始使用囉" in recorder.replied_texts[0][1]


def test_other_actions_do_not_call_complete_profile(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    called = {"complete": False}
    monkeypatch.setattr(profile_repo, "complete_profile", lambda user_id: called.__setitem__("complete", True))
    monkeypatch.setattr(profile_repo, "start_onboarding", lambda user_id: None)

    main._handle_profile_action("start", "U1", "reply-7")

    assert called["complete"] is False


# ---------------------------------------------------------------------------
# 測項 16：查看、修改、刪除流程正常
# ---------------------------------------------------------------------------


def test_view_action_shows_profile_view_flex(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    monkeypatch.setattr(
        profile_repo,
        "get_profile",
        lambda user_id: {
            "onboarding_status": "completed",
            "consent_personalization": True,
            "current_supplements": ["紅麴"],
            "chronic_conditions": ["高血壓"],
            "allergies": ["魚類"],
            "special_conditions": [],
            "medication_or_diet_notes": ["低鈉飲食"],
            "last_reviewed_at": "2026-08-01T00:00:00+00:00",
        },
    )

    main._handle_profile_action("view", "U1", "reply-8")

    assert len(recorder.replied_flex) == 1
    flex_content = recorder.replied_flex[0][2]
    body_text = str(flex_content["body"]["contents"])
    assert "紅麴" in body_text
    assert "由您自行提供" in body_text


def test_edit_action_restarts_onboarding(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    captured = {}
    monkeypatch.setattr(profile_repo, "restart_onboarding", lambda user_id: captured.setdefault("called", user_id) or {"onboarding_status": "in_progress"})

    main._handle_profile_action("edit", "U1", "reply-9")

    assert captured["called"] == "U1"
    assert recorder.replied_texts


def test_delete_request_shows_confirmation_then_delete_confirm_deletes(monkeypatch):
    recorder = _patch_reply(monkeypatch)
    deleted = {"called": False}
    monkeypatch.setattr(profile_repo, "soft_delete_profile", lambda user_id: deleted.__setitem__("called", True))

    main._handle_profile_action("delete_request", "U1", "reply-10")
    assert len(recorder.replied_flex) == 1
    assert recorder.replied_flex[0][1] == "確認刪除個人化設定"

    main._handle_profile_action("delete_confirm", "U1", "reply-11")
    assert deleted["called"] is True
    assert "已刪除您的個人化設定" in recorder.replied_texts[-1][1]
