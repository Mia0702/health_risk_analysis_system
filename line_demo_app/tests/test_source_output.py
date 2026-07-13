from line_demo_app.report_agent import generate_demo_report
from line_demo_app.templates import build_source_flex


SOURCE = {
    "source_id": "source_001", "title": "魚油健康食品規格標準",
    "url": "https://www.fda.gov.tw/tc/siteListContent.aspx?id=42061&sid=1758",
    "domain": "fda.gov.tw", "organization": "衛生福利部食品藥物管理署",
    "source_type": "government_regulation", "official_level": "official",
    "supports": ["ingredient_standard"], "verification_status": "verified",
}


def _actions(value):
    if isinstance(value, dict):
        if "action" in value:
            yield value["action"]
        for child in value.values():
            yield from _actions(child)
    elif isinstance(value, list):
        for child in value:
            yield from _actions(child)


def test_report_agent_carries_evidence_sources():
    report = generate_demo_report({"knowledge_retrieval_stage": {"result": {"general_sources": [SOURCE]}}})
    assert report["evidence_sources"] == [SOURCE]
    assert "官方" in report["source_disclaimer"]


def test_source_flex_has_uri_action():
    flex = build_source_flex([SOURCE])
    actions = list(_actions(flex))
    assert any(action["type"] == "uri" and action["uri"] == SOURCE["url"] for action in actions)


def test_source_flex_without_verified_source_has_warning():
    flex = build_source_flex([])
    assert "尚未連結到已驗證" in str(flex)


def test_final_push_contains_two_message_objects(monkeypatch):
    from line_demo_app.tests.test_line_webhook_background import _load_tasks
    webhook_tasks = _load_tasks(monkeypatch)
    captured = {}
    monkeypatch.setattr(webhook_tasks, "push_messages", lambda user_id, messages: captured.update(user_id=user_id, messages=messages))
    webhook_tasks.push_final_report("user", {"type": "bubble"}, {"type": "bubble"})
    assert len(captured["messages"]) == 2
    assert all(message["type"] == "flex" for message in captured["messages"])
