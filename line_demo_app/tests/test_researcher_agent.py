import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from line_demo_app import researcher_agent


def test_analyze_user_text_or_link_calls_text_pipeline(monkeypatch):
    captured = {}

    def fake_run_research_pipeline(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "called_with": kwargs}

    monkeypatch.setattr(researcher_agent, "run_research_pipeline", fake_run_research_pipeline)

    monkeypatch.setattr(researcher_agent, "KNOWLEDGE_ADAPTER", "local_csv")
    result = researcher_agent.analyze_user_text_or_link("plain health claim")

    assert result["ok"] is True
    assert captured["input_type"] == "text"
    assert captured["text"] == "plain health claim"
    assert captured["knowledge_adapter"] == "local_csv"

    result = researcher_agent.analyze_user_text_or_link("這是一段文字")

    assert result["ok"] is True
    assert captured["input_type"] == "text"
    assert captured["text"] == "這是一段文字"


def test_analyze_user_text_or_link_calls_link_pipeline(monkeypatch):
    captured = {}

    def fake_run_research_pipeline(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "called_with": kwargs}

    monkeypatch.setattr(researcher_agent, "run_research_pipeline", fake_run_research_pipeline)

    monkeypatch.setattr(researcher_agent, "KNOWLEDGE_ADAPTER", "neo4j")

    result = researcher_agent.analyze_user_text_or_link("https://example.com/article")

    assert result["ok"] is True
    assert captured["input_type"] == "link"
    assert captured["url"] == "https://example.com/article"
    assert captured["include_link_images"] is True

    assert captured["knowledge_adapter"] == "neo4j"


def test_analyze_user_image_calls_image_pipeline(monkeypatch):
    captured = {}

    def fake_run_research_pipeline(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "called_with": kwargs}

    monkeypatch.setattr(researcher_agent, "run_research_pipeline", fake_run_research_pipeline)
    result = researcher_agent.analyze_user_image("inputs/example.jpg")

    assert result["ok"] is True
    assert captured["input_type"] == "image"
    assert captured["image_path"] == "inputs/example.jpg"
    assert captured["save_outputs"] is True
    assert captured["knowledge_adapter"] == researcher_agent.KNOWLEDGE_ADAPTER


def test_analyze_user_speech_calls_speech_pipeline(monkeypatch):
    captured = {}

    def fake_run_research_pipeline(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "called_with": kwargs}

    monkeypatch.setattr(researcher_agent, "run_research_pipeline", fake_run_research_pipeline)
    result = researcher_agent.analyze_user_speech("inputs/example.m4a")

    assert result["ok"] is True
    assert captured["input_type"] == "speech"
    assert captured["audio_path"] == "inputs/example.m4a"
    assert captured["save_outputs"] is True
    assert captured["knowledge_adapter"] == researcher_agent.KNOWLEDGE_ADAPTER

