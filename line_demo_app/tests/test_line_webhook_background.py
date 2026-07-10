import importlib
import sys
import types
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR.parent))


def _load_tasks(monkeypatch):
    monkeypatch.setenv("LINE_CHANNEL_SECRET", "test_secret")
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "test_token")
    for module_name in list(sys.modules):
        if module_name in {"line_demo_app.webhook_tasks", "line_demo_app.line_utils"}:
            sys.modules.pop(module_name, None)
    fake_line_utils = types.ModuleType("line_demo_app.line_utils")
    fake_line_utils.download_line_message_content = lambda message_id, output_path: output_path
    fake_line_utils.push_flex = lambda user_id, alt_text, flex_content: None
    fake_line_utils.push_text = lambda user_id, text: None
    fake_line_utils.reply_text = lambda reply_token, text: None
    sys.modules["line_demo_app.line_utils"] = fake_line_utils
    return importlib.import_module("line_demo_app.webhook_tasks")


def test_reply_processing_message_uses_waiting_text(monkeypatch):
    tasks = _load_tasks(monkeypatch)
    captured = {}

    def fake_reply_text(reply_token, text):
        captured["reply_token"] = reply_token
        captured["text"] = text

    monkeypatch.setattr(tasks, "reply_text", fake_reply_text)

    tasks.reply_processing_message("reply-token-1")

    assert captured == {
        "reply_token": "reply-token-1",
        "text": "🤖 多模態 Agent 正在分析，請稍候...",
    }


def test_push_final_report_calls_push_flex(monkeypatch):
    tasks = _load_tasks(monkeypatch)
    captured = {}
    flex_content = {"type": "bubble"}

    def fake_push_flex(user_id, alt_text, content):
        captured["user_id"] = user_id
        captured["alt_text"] = alt_text
        captured["content"] = content

    monkeypatch.setattr(tasks, "push_flex", fake_push_flex)

    tasks.push_final_report("user-1", flex_content)

    assert captured["user_id"] == "user-1"
    assert captured["alt_text"] == "Health Risk Analysis Report"
    assert captured["content"] is flex_content


def test_background_failure_pushes_error_text(monkeypatch):
    tasks = _load_tasks(monkeypatch)
    captured = {}

    def fail_pipeline(payload):
        raise RuntimeError("simulated failure")

    def fake_push_text(user_id, text):
        captured["user_id"] = user_id
        captured["text"] = text

    monkeypatch.setattr(tasks, "build_pipeline_result", fail_pipeline)
    monkeypatch.setattr(tasks, "push_text", fake_push_text)

    tasks.process_event_in_background(
        {
            "user_id": "user-1",
            "input_type": "text",
            "text": "hello",
        }
    )

    assert captured == {
        "user_id": "user-1",
        "text": "分析過程發生問題，請稍後再試，或換一種輸入方式。",
    }
