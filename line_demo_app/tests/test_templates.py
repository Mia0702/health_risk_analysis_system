from line_demo_app.templates import build_risk_report_flex


def test_build_risk_report_flex_returns_dict():
    report = {
        "title": "保健食品風險分析報告",
        "risk_level": "medium",
        "summary": "偵測到中等風險宣稱特徵。",
        "main_claims": ["宣稱一", "宣稱二"],
        "risk_signals": ["風險一"],
        "suggestion": "請諮詢專業人士。",
    }

    flex = build_risk_report_flex(report)
    assert isinstance(flex, dict)
    assert flex["type"] == "bubble"
    assert "body" in flex
    assert "header" in flex
    # 全面繁體中文：header 標題不可再出現英文本體。
    assert flex["header"]["contents"][0]["text"] == "保健食品風險分析報告"


def test_build_risk_report_flex_limits_interaction_warnings():
    report = {
        "risk_level": "high",
        "summary": "知識庫比對到交互作用警示。",
        "main_claims": [],
        "risk_signals": [],
        "interaction_warnings": [
            {"subject": f"s{i}", "object": f"o{i}", "severity": "high", "description": "desc"}
            for i in range(5)
        ],
    }

    flex = build_risk_report_flex(report)
    body_contents = flex["body"]["contents"]
    interaction_sections = [
        item
        for item in body_contents
        if item.get("type") == "box"
        and item.get("contents")
        and item["contents"][0].get("text") == "交互作用警示"
    ]
    assert len(interaction_sections) == 1
    assert len(interaction_sections[0]["contents"]) == 4
