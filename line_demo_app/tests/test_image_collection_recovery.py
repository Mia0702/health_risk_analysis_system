from pathlib import Path
from types import SimpleNamespace
import sys

from fastapi.testclient import TestClient
import pytest

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import line_utils
import main
import pending_multimodal_bundle as pmb


class FakeTimer:
    instances = []

    def __init__(self, interval, function, args=()):
        self.interval, self.function, self.args = interval, function, args
        self.cancelled = False
        self.started = False
        self.daemon = False
        self.__class__.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        self.function(*self.args)


class RecordingTasks:
    def __init__(self):
        self.calls = []

    def add_task(self, func, *args, **kwargs):
        self.calls.append((func, args, kwargs))


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    pmb._reset_store_for_tests()
    FakeTimer.instances.clear()
    main._PROCESSED_WEBHOOK_EVENTS.clear()
    for user_id in list(main._IMAGE_COLLECTION_TIMERS):
        main._cancel_image_collection_timer(user_id)
    monkeypatch.setattr(main, "_IMAGE_TIMER_FACTORY", FakeTimer)
    yield
    pmb._reset_store_for_tests()
    for user_id in list(main._IMAGE_COLLECTION_TIMERS):
        main._cancel_image_collection_timer(user_id)


def ready_bundle(user_id="u1"):
    bundle = pmb.create_bundle(user_id)
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"product_name": "魚油"},
        entities={}, raw_analysis_text="魚油", line_message_id="m1",
    )
    return bundle


def test_image_reply_contains_start_and_cancel_quick_reply(monkeypatch):
    captured = []

    class FakeApiClient:
        def __init__(self, configuration): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass

    class FakeMessagingApi:
        def __init__(self, client): pass
        def reply_message(self, request): captured.append(request)

    monkeypatch.setattr(line_utils, "ApiClient", FakeApiClient)
    monkeypatch.setattr(line_utils, "MessagingApi", FakeMessagingApi)
    line_utils.reply_text("token", line_utils.IMAGE_COLLECTION_ACK_TEXT)
    payload = captured[0].to_dict()
    actions = payload["messages"][0]["quickReply"]["items"]
    assert [item["action"]["label"] for item in actions] == ["開始分析", "取消本次查詢"]
    assert [item["action"]["text"] for item in actions] == ["開始分析", "取消本次查詢"]


def test_new_image_resets_timeout_and_users_are_isolated():
    b1 = ready_bundle("u1")
    main._schedule_image_collection_timeout("u1", b1["bundle_id"])
    first = FakeTimer.instances[-1]
    main._schedule_image_collection_timeout("u1", b1["bundle_id"])
    second = FakeTimer.instances[-1]
    b2 = ready_bundle("u2")
    main._schedule_image_collection_timeout("u2", b2["bundle_id"])
    assert first.cancelled is True
    assert second.cancelled is False
    assert set(main._IMAGE_COLLECTION_TIMERS) == {"u1", "u2"}


def test_reminder_once_then_expiry_cleans_without_auto_analysis(monkeypatch):
    bundle = ready_bundle()
    pushed_flex, pushed_text = [], []
    monkeypatch.setattr(main, "push_flex", lambda *args: pushed_flex.append(args))
    monkeypatch.setattr(main, "push_text", lambda *args: pushed_text.append(args))
    main._schedule_image_collection_timeout("u1", bundle["bundle_id"])
    reminder, expiry = FakeTimer.instances[-2:]
    assert reminder.interval == main.IMAGE_COLLECTION_REMINDER_SECONDS == 20
    assert expiry.interval == main.IMAGE_COLLECTION_EXPIRE_SECONDS == 60
    reminder.fire()
    assert len(pushed_flex) == 1
    assert pmb.get_active_bundle_for_owner("u1") is bundle
    expiry.fire()
    assert pmb.get_active_bundle_for_owner("u1") is None
    assert pushed_text[-1][1] == "本次圖片查詢已逾時結束，現在可以直接輸入新的問題。"


def test_timeout_failure_cleans_session(monkeypatch):
    bundle = ready_bundle()
    monkeypatch.setattr(main, "push_text", lambda *args: (_ for _ in ()).throw(RuntimeError()))
    main._schedule_image_collection_timeout("u1", bundle["bundle_id"])
    FakeTimer.instances[-1].fire()
    assert pmb.get_bundle(bundle["bundle_id"], "u1") is None
    assert "u1" not in main._IMAGE_COLLECTION_TIMERS


def test_cancel_clears_bundle_and_timer(monkeypatch):
    bundle = ready_bundle()
    main._schedule_image_collection_timeout("u1", bundle["bundle_id"])
    replies = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(text))
    main._handle_multimodal_text_message("u1", "取消", bundle, "token", RecordingTasks())
    assert pmb.get_bundle(bundle["bundle_id"], "u1") is None
    assert replies == ["已取消本次圖片查詢，現在可以輸入新的問題。"]
    assert FakeTimer.instances[-1].cancelled is True


def text_event(event_id, text, user_id="u1"):
    return SimpleNamespace(
        type="message", webhook_event_id=event_id, reply_token="reply",
        source=SimpleNamespace(user_id=user_id),
        message=SimpleNamespace(type="text", id=f"msg-{event_id}", text=text),
    )


def run_callback(monkeypatch, events, tasks):
    monkeypatch.setattr(main.parser, "parse", lambda body, signature: events)
    return TestClient(main.app).post("/callback", content=b"{}", headers={"X-Line-Signature": "x"})


def prepare_text_route(monkeypatch, tasks):
    monkeypatch.setattr(main.profile_repo, "get_profile", lambda user_id: None)
    monkeypatch.setattr(main, "reply_text", lambda *args: None)
    monkeypatch.setattr(main, "reply_flex", lambda *args: None)
    monkeypatch.setattr(main, "classify_intent", lambda text: "interaction_query")
    monkeypatch.setattr(main, "_build_query_first_pending_candidates", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        main, "_run_text_analysis_and_push",
        lambda *args: tasks.calls.append((main._run_text_analysis_and_push, args, {})),
    )


def test_ordinary_text_stays_in_image_mode_as_supplement(monkeypatch):
    bundle = ready_bundle()
    main._schedule_image_collection_timeout("u1", bundle["bundle_id"])
    tasks = RecordingTasks()
    prepare_text_route(monkeypatch, tasks)
    response = run_callback(monkeypatch, [text_event("evt-supp", "這是產品背面的標示")], tasks)
    assert response.status_code == 200
    assert pmb.get_active_bundle_for_owner("u1") is bundle
    assert bundle["supplemental_texts"] == ["這是產品背面的標示"]
    assert not tasks.calls


def test_question_waits_for_choice_then_switch_uses_saved_text(monkeypatch):
    bundle = ready_bundle()
    tasks = RecordingTasks()
    flexes = []
    prepare_text_route(monkeypatch, tasks)
    monkeypatch.setattr(main, "reply_flex", lambda *args: flexes.append(args))
    question = "鈣會影響 levothyroxine 的吸收嗎？"
    response = run_callback(monkeypatch, [text_event("evt-question", question)], tasks)
    assert response.status_code == 200
    assert pmb.get_active_bundle_for_owner("u1") is bundle
    assert bundle["pending_text"] == question
    assert not tasks.calls
    assert "加入圖片說明" in str(flexes[-1]) and "改問新問題" in str(flexes[-1])

    main._handle_multimodal_bundle_postback(
        "switch_pending_text_to_question", bundle["bundle_id"], "u1", "reply", tasks
    )
    assert pmb.get_bundle(bundle["bundle_id"], "u1") is None
    assert any(call[1][1] == question for call in tasks.calls)


def test_operation_flex_has_large_clear_actions():
    flex = main.build_multimodal_image_receipt_flex(2, "bundle-id")
    text = str(flex)
    assert "已收到圖片" in text
    assert "目前已收到 2 張" in text
    assert "✅ 圖片傳完，開始分析" in text
    assert "✕ 取消這次查詢" in text
    assert flex["footer"]["layout"] == "vertical"
    assert "action=start_multimodal_analysis&bundle_id=bundle-id" in text


def test_duplicate_webhook_event_is_processed_once(monkeypatch):
    tasks = RecordingTasks()
    prepare_text_route(monkeypatch, tasks)
    event = text_event("same-event", "Omega-3 可以降低三酸甘油脂嗎？")
    response = run_callback(monkeypatch, [event, event], tasks)
    assert response.status_code == 200
    assert sum(call[0] is main._run_text_analysis_and_push for call in tasks.calls) == 1
