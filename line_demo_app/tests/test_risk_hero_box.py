import json

from line_demo_app.templates import (
    build_claim_analysis_flex,
    build_flex_for_report,
    build_interaction_query_flex,
    build_risk_level_hero_box,
)


def _text(value):
    return json.dumps(value, ensure_ascii=False)


def test_risk_hero_box_high_is_prominent_and_translates_input_type():
    hero = build_risk_level_hero_box("high", "text")
    assert hero["backgroundColor"] == "#FBEAEA"
    assert hero["cornerRadius"] == "16px"
    assert hero["paddingAll"] == "18px"
    assert hero["contents"][0]["text"] == "風險等級：高"
    assert hero["contents"][0]["size"] == "xxl"
    assert hero["contents"][0]["weight"] == "bold"
    assert hero["contents"][1]["text"] == "輸入類型：文字"


def test_risk_hero_box_has_level_specific_colors():
    expected = {
        "medium": ("#FFF4E5", "#E37400"),
        "low": ("#EAF7EE", "#1E8E3E"),
        "unknown": ("#F1F3F4", "#5F6368"),
    }
    for level, (background, color) in expected.items():
        hero = build_risk_level_hero_box(level)
        assert hero["backgroundColor"] == background
        assert hero["contents"][0]["color"] == color
        assert len(hero["contents"]) == 1


def test_interaction_and_claim_cards_put_hero_before_input_analysis():
    for builder, title in [
        (build_interaction_query_flex, "食藥／保健品交互作用分析"),
        (build_claim_analysis_flex, "宣稱內容分析"),
    ]:
        flex = builder({"title": title, "risk_level": "high", "input_type": "text", "input_analysis": "測試查詢目的"})
        body = flex["body"]["contents"]
        assert body[0]["backgroundColor"] == "#FBEAEA"
        assert body[0]["contents"][0]["text"] == "風險等級：高"
        assert body[1]["text"] == "輸入內容分析"


def test_non_risk_intents_do_not_render_risk_hero():
    for intent in ["product_query", "registration_query", "ingredient_effect_query", "general_query"]:
        rendered = _text(build_flex_for_report({"intent_type": intent, "title": "測試", "input_analysis": "測試"}))
        assert "風險等級" not in rendered
        assert "#FBEAEA" not in rendered
