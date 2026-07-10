import json

from line_demo_app.templates import (
    build_risk_report_flex,
    translate_input_type,
    translate_risk_level,
)


ENGLISH_FIXED_TEXT = [
    "Health Risk Analysis",
    "AI-assisted screening report",
    "Risk Level",
    "Input:",
    "Main Claims",
    "Risk Signals",
    "Suggestion",
    "No interaction match was found",
    "No matching interaction was found",
]


def _flex_text(flex: dict) -> str:
    return json.dumps(flex, ensure_ascii=False)


def test_translate_risk_level():
    assert translate_risk_level("high") == "高"
    assert translate_risk_level("High") == "高"
    assert translate_risk_level("medium") == "中"
    assert translate_risk_level("Low") == "低"
    assert translate_risk_level("unknown") == "未知"
    assert translate_risk_level("???") == "未知"


def test_translate_input_type():
    assert translate_input_type("text") == "文字"
    assert translate_input_type("image") == "圖片"
    assert translate_input_type("speech") == "語音"
    assert translate_input_type("audio") == "語音"
    assert translate_input_type("link") == "連結"
    assert translate_input_type("url") == "連結"
    assert translate_input_type("unknown") == "未知"


def test_build_risk_report_flex_returns_chinese_dict():
    report = {
        "title": "保健食品風險分析",
        "risk_level": "medium",
        "summary": "偵測到中度風險訊號，建議搭配可靠來源進一步確認。",
        "main_claims": ["宣稱 1", "宣稱 2"],
        "risk_signals": ["訊號 1"],
        "suggestion": "建議諮詢醫師或藥師。",
    }

    flex = build_risk_report_flex(report)
    text = _flex_text(flex)

    assert isinstance(flex, dict)
    assert flex["type"] == "bubble"
    assert "保健食品風險分析" in text
    assert "AI 輔助初步篩檢報告" in text
    assert "風險等級：中" in text
    assert "輸入類型：未知" in text
    assert "主要宣稱" in text
    assert "風險訊號" in text
    assert "建議" in text
    assert "本結果僅供初步風險篩檢與學術展示使用" in text


def test_build_risk_report_flex_has_no_english_fixed_text():
    report = {
        "risk_level": "high",
        "summary": "偵測到高風險訊號，請勿直接相信或轉傳此內容，建議進一步查證。",
        "main_claims": ["這款產品可以根治糖尿病。"],
        "risk_signals": ["涉及治療、治癒或預防疾病的宣稱，需要醫療與法規證據支持。"],
        "suggestion": "建議不要僅依此內容判斷；若涉及疾病、用藥或身體不適，請諮詢醫師或藥師。",
        "knowledge_status": "not_found",
    }

    text = _flex_text(build_risk_report_flex(report))

    for fixed_text in ENGLISH_FIXED_TEXT:
        assert fixed_text not in text


def test_build_risk_report_flex_limits_interaction_warnings():
    report = {
        "risk_level": "high",
        "summary": "知識庫找到可能的食藥／保健品交互作用警示。",
        "main_claims": [],
        "risk_signals": [],
        "interaction_warnings": [
            {"subject": f"魚油{i}", "object": "抗凝血劑", "severity": "high", "description": "可能影響凝血效果"}
            for i in range(5)
        ],
    }

    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    body_contents = flex["body"]["contents"]
    interaction_sections = [
        item
        for item in body_contents
        if item.get("type") == "box"
        and item.get("contents")
        and item["contents"][0].get("text") == "食藥／保健品交互作用"
    ]

    assert len(interaction_sections) == 1
    assert len(interaction_sections[0]["contents"]) == 4
    assert "風險：高" in text
    assert "× 抗凝血劑" in text


def test_build_risk_report_flex_includes_claim_keyword_section():
    report = {
        "risk_level": "high",
        "summary": "偵測到可疑宣稱關鍵詞。",
        "main_claims": [],
        "risk_signals": [],
        "claim_keyword_warnings": [
            {
                "keyword": "根治",
                "risk_level": "high",
                "category": "疾病治療",
                "reason": "涉及疾病治療宣稱",
                "risk_weight": 40,
            }
        ],
    }

    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    body_contents = flex["body"]["contents"]
    claim_sections = [
        item
        for item in body_contents
        if item.get("type") == "box"
        and item.get("contents")
        and item["contents"][0].get("text") == "可疑宣稱關鍵詞"
    ]

    assert len(claim_sections) == 1
    assert "⚠ 關鍵詞：根治" in text
    assert "類型：疾病治療" in text
    assert "原因：涉及疾病治療宣稱" in text
