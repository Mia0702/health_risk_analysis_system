from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks

from line_demo_app import multi_input_orchestrator as orchestrator
from line_demo_app import session_manager as sessions


@pytest.fixture(autouse=True)
def clean_sessions():
    for user_id in list(sessions.ACTIVE_SESSIONS):
        sessions.clear_session(user_id)
    yield
    for user_id in list(sessions.ACTIVE_SESSIONS):
        sessions.clear_session(user_id)


def _session_image_path(user_id: str, name: str) -> Path:
    session = sessions.create_or_get_session(user_id)
    folder = sessions.SESSION_INPUT_ROOT / session["session_id"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"mock-image")
    return path


def test_same_user_images_share_session_and_different_users_are_isolated():
    a1 = _session_image_path("user-a", "image_001.jpg")
    sessions.add_image_message("user-a", "a-1", str(a1))
    a2 = _session_image_path("user-a", "image_002.jpg")
    sessions.add_image_message("user-a", "a-2", str(a2))
    b1 = _session_image_path("user-b", "image_001.jpg")
    sessions.add_image_message("user-b", "b-1", str(b1))

    user_a = sessions.get_session("user-a")
    user_b = sessions.get_session("user-b")
    assert len(user_a["images"]) == 2
    assert len(user_b["images"]) == 1
    assert user_a["session_id"] != user_b["session_id"]
    assert all(item["message_id"].startswith("a-") for item in user_a["images"])


def test_text_joins_existing_attachment_and_image_limit_is_enforced():
    for index in range(5):
        path = _session_image_path("user-a", f"image_{index + 1:03d}.jpg")
        sessions.add_image_message("user-a", str(index), str(path))
    session = sessions.add_text_message("user-a", "這個保健品是否有登記在案？")
    assert session["texts"] == ["這個保健品是否有登記在案？"]
    with pytest.raises(sessions.SessionLimitError, match="最多可上傳 5 張圖片"):
        sessions.add_image_message("user-a", "six", "unused.jpg")


def test_clear_session_deletes_temporary_directory():
    path = _session_image_path("user-a", "image_001.jpg")
    sessions.add_image_message("user-a", "1", str(path))
    folder = path.parent
    sessions.clear_session("user-a")
    assert sessions.get_session("user-a") is None
    assert not folder.exists()


def test_session_expires_after_ten_minutes_and_deletes_files():
    path = _session_image_path("user-a", "image_001.jpg")
    sessions.add_image_message("user-a", "1", str(path))
    stale = datetime.now(timezone.utc) - timedelta(minutes=11)
    sessions.ACTIVE_SESSIONS["user-a"]["updated_at"] = stale.isoformat()
    assert sessions.cleanup_expired_sessions() == 1
    assert sessions.get_session("user-a") is None
    assert not path.parent.exists()


def _mock_pipeline() -> dict:
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "combined"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {}}},
    }


def test_multi_image_ocr_merge_dedupes_ingredients_and_keeps_source_labels(monkeypatch):
    def fake_image(path):
        if path.endswith("front.jpg"):
            return {
                "ocr_text": "魚油膠囊\nEPA",
                "entities": {"product_name": "魚油膠囊", "ingredients": ["EPA", "DHA"]},
            }
        return {
            "ocr_text": "EPA\nDHA",
            "entities": {"product_name": "魚油膠囊", "ingredients": ["EPA", "維生素E"]},
        }

    monkeypatch.setattr(orchestrator, "IMAGE_ANALYZER", fake_image)
    monkeypatch.setattr(orchestrator, "COMBINED_ANALYZER", lambda text, intent: _mock_pipeline())
    session = {
        "session_id": "s1", "user_id": "u1", "texts": ["成分是什麼？"],
        "images": [{"local_path": "front.jpg"}, {"local_path": "back.jpg"}],
        "audio": [], "links": [],
    }
    result = orchestrator.analyze_session(session)
    stage = result["multi_input_stage"]
    assert "[圖片 1]" in stage["combined_image_text"]
    assert "[圖片 2]" in stage["combined_image_text"]
    assert stage["merged_entities"]["ingredients"] == ["EPA", "DHA", "維生素E"]
    assert stage["combined_image_text"].count("EPA") == 1


def test_conflicting_certificate_numbers_are_reported(monkeypatch):
    results = iter([
        {"ocr_text": "證號 A001", "entities": {"certificate_no": "A001"}},
        {"ocr_text": "證號 B002", "entities": {"certificate_no": "B002"}},
    ])
    monkeypatch.setattr(orchestrator, "IMAGE_ANALYZER", lambda path: next(results))
    monkeypatch.setattr(orchestrator, "COMBINED_ANALYZER", lambda text, intent: _mock_pipeline())
    monkeypatch.setattr(orchestrator, "PRODUCT_QUERY", lambda **kwargs: {"products": []})
    session = {
        "session_id": "s1", "user_id": "u1", "texts": ["是否有登記？"],
        "images": [{"local_path": "1.jpg"}, {"local_path": "2.jpg"}], "audio": [], "links": [],
    }
    conflicts = orchestrator.analyze_session(session)["input_conflicts"]
    assert conflicts == [{
        "field": "certificate_no",
        "values": ["A001", "B002"],
        "message": "不同圖片辨識出不同許可證字號，請確認是否為同一產品。",
    }]


def test_registration_query_prioritizes_certificate_number(monkeypatch):
    calls = []
    monkeypatch.setattr(orchestrator, "IMAGE_ANALYZER", lambda path: {
        "ocr_text": "魚油 衛部健食字第A12345號",
        "entities": {"product_name": "魚油膠囊", "brand": "測試牌", "certificate_no": "A12345"},
    })
    monkeypatch.setattr(orchestrator, "COMBINED_ANALYZER", lambda text, intent: _mock_pipeline())
    monkeypatch.setattr(orchestrator, "PRODUCT_QUERY", lambda **kwargs: calls.append(kwargs) or {"products": []})
    session = {
        "session_id": "s1", "user_id": "u1", "texts": ["這個保健品是否有登記在案？"],
        "images": [{"local_path": "1.jpg"}], "audio": [], "links": [],
    }
    result = orchestrator.analyze_session(session)
    assert result["intent_stage"]["result"]["intent_type"] == "registration_query"
    assert calls == [{"certificate_no": "A12345"}]
    assert result["multi_input_stage"]["registration_query_used"] == {"certificate_no": "A12345"}


def test_collecting_image_does_not_call_research_pipeline(monkeypatch):
    from line_demo_app import webhook_tasks

    replies = []
    monkeypatch.setattr(webhook_tasks, "download_line_message_content", lambda message_id, path: path.write_bytes(b"x") or path)
    monkeypatch.setattr(webhook_tasks, "_reply_session_status", lambda token, text: replies.append((token, text)))
    monkeypatch.setattr(webhook_tasks, "analyze_session", lambda session: pytest.fail("pipeline called while collecting"))
    webhook_tasks.collect_media_in_background(
        {"user_id": "user-a", "input_type": "image", "message_id": "image-1"}, "reply-1"
    )
    assert len(sessions.get_session("user-a")["images"]) == 1
    assert replies and "第 1 張圖片" in replies[0][1]


def test_start_analysis_calls_orchestrator_and_pushes_two_cards(monkeypatch):
    from line_demo_app import webhook_tasks

    pushed = []
    completed = []
    monkeypatch.setattr(webhook_tasks, "analyze_session", lambda session: _mock_pipeline())
    monkeypatch.setattr(webhook_tasks, "generate_demo_report", lambda result: {"evidence_sources": []})
    monkeypatch.setattr(webhook_tasks, "build_flex_for_report", lambda report: {"type": "bubble", "id": "report"})
    monkeypatch.setattr(webhook_tasks, "build_source_flex", lambda sources, disclaimer: {"type": "bubble", "id": "sources"})
    monkeypatch.setattr(webhook_tasks, "push_messages", lambda user, messages: pushed.append((user, messages)))
    monkeypatch.setattr(webhook_tasks, "complete_session", lambda user: completed.append(user))
    webhook_tasks.process_session_in_background({"user_id": "user-a", "session_id": "s1"})
    assert len(pushed) == 1
    assert len(pushed[0][1]) == 2
    assert [item["contents"]["id"] for item in pushed[0][1]] == ["report", "sources"]
    assert completed == ["user-a"]


def test_webhook_schedules_collection_and_returns_ok_without_running_task(monkeypatch):
    monkeypatch.setenv("LINE_CHANNEL_SECRET", "test")
    from line_demo_app import main

    event = SimpleNamespace(
        type="message", reply_token="reply", source=SimpleNamespace(user_id="user-a"),
        message=SimpleNamespace(type="image", id="img-1"),
    )
    monkeypatch.setattr(main.parser, "parse", lambda body, signature: [event])

    class Request:
        headers = {"X-Line-Signature": "signature"}
        async def body(self):
            return b"{}"

    background = BackgroundTasks()
    result = asyncio.run(main.callback(Request(), background))
    assert result == {"status": "ok"}
    assert len(background.tasks) == 1
    assert len(sessions.get_session("user-a")["images"]) == 1
    assert not Path(sessions.get_session("user-a")["images"][0]["local_path"]).exists()
