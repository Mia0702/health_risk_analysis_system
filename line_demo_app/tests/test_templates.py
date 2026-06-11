from line_demo_app.templates import build_risk_report_flex


def test_build_risk_report_flex_returns_dict():
    report = {
        "title": "風險分析摘要",
        "risk_level": "medium",
        "summary": "測試摘要",
        "main_claims": ["宣稱 1", "宣稱 2"],
        "risk_signals": ["可疑訊號 1"],
        "suggestion": "請審慎評估。",
    }

    flex = build_risk_report_flex(report)
    assert isinstance(flex, dict)
    assert flex["type"] == "bubble"
    assert "body" in flex
    assert "header" in flex
