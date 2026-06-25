from line_demo_app.templates import build_risk_report_flex


def test_build_risk_report_flex_returns_dict():
    report = {
        "title": "Health Risk Analysis Report",
        "risk_level": "medium",
        "summary": "Some risk signals were found.",
        "main_claims": ["Claim 1", "Claim 2"],
        "risk_signals": ["Signal 1"],
        "suggestion": "Check with a qualified professional.",
    }

    flex = build_risk_report_flex(report)
    assert isinstance(flex, dict)
    assert flex["type"] == "bubble"
    assert "body" in flex
    assert "header" in flex


def test_build_risk_report_flex_limits_interaction_warnings():
    report = {
        "risk_level": "high",
        "summary": "Knowledge Retrieval found warnings.",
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
        and item["contents"][0].get("text") == "Interaction Warnings"
    ]
    assert len(interaction_sections) == 1
    assert len(interaction_sections[0]["contents"]) == 4
