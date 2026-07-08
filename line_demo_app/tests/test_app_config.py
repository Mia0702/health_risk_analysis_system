import importlib

import line_demo_app.app_config as app_config


def test_knowledge_adapter_env(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_ADAPTER", "neo4j")
    reloaded = importlib.reload(app_config)

    assert reloaded.KNOWLEDGE_ADAPTER == "neo4j"
