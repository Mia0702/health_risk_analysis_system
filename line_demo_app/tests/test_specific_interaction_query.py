import json

from line_demo_app.intent_classifier import classify_user_intent
from line_demo_app.report_agent import generate_demo_report
from line_demo_app.templates import build_flex_for_report


ROWS = [
    {"subject": "魚油", "object": "非類固醇抗發炎藥物（NSAIDs）", "severity": "high", "reason_mechanism": "NSAID reason"},
    {"subject": "魚油", "object": "降血壓藥物", "severity": "high", "reason_mechanism": "EPA 可能加強部分降血壓藥物作用。", "recommendation": "不建議自行併用；請先詢問醫師或藥師。"},
    {"subject": "魚油", "object": "紅麴", "severity": "medium", "reason_mechanism": "red yeast reason"},
    {"subject": "魚油", "object": "抗凝血劑", "severity": "medium", "reason_mechanism": "可能影響凝血效果"},
]


def make_report(text):
    intent = classify_user_intent(text)
    pipeline = {
        "pipeline": {"input_type": "text"},
        "intent_stage": {"status": "success", "result": intent},
        "knowledge_retrieval_stage": {"status": "partial", "result": {"interaction_results": ROWS}},
    }
    return intent, generate_demo_report(pipeline)


def test_case_1_specific_antihypertensive_pair_only():
    intent, report = make_report("魚油可以跟降血壓藥一起吃嗎？")
    rendered = json.dumps(build_flex_for_report(report), ensure_ascii=False)
    assert intent["interaction_query_mode"] == "specific_pair"
    assert [item["object"] for item in report["interaction_warnings"]] == ["降血壓藥物"]
    assert "魚油 × 降血壓藥物" in rendered
    assert all(term not in rendered for term in ["NSAIDs", "紅麴", "抗凝血劑"])
    assert "直接回答" in rendered


def test_case_2_specific_anticoagulant_pair_only():
    _, report = make_report("我正在吃抗凝血劑，可以吃魚油嗎？")
    assert [item["object"] for item in report["interaction_warnings"]] == ["抗凝血劑"]


def test_case_3_open_ended_keeps_multiple_but_flex_limits_three():
    intent, report = make_report("魚油不能和什麼一起吃？")
    rendered = json.dumps(build_flex_for_report(report), ensure_ascii=False)
    assert intent["interaction_query_mode"] == "open_ended"
    assert len(report["interaction_warnings"]) == 3
    assert rendered.count("交互作用對象") == 3


def test_case_4_missing_specific_pair_does_not_show_other_objects():
    _, report = make_report("魚油可以跟某個不存在的藥一起吃嗎？")
    rendered = json.dumps(build_flex_for_report(report), ensure_ascii=False)
    assert report["interaction_query_mode"] == "specific_pair"
    assert report["interaction_status"] == "not_found"
    assert report["interaction_warnings"] == []
    assert "不代表可以安全併用" in rendered
    assert all(term not in rendered for term in ["NSAIDs", "紅麴", "抗凝血劑"])


def test_case_5_high_blood_pressure_drug_alias_matches():
    intent, report = make_report("魚油可以跟高血壓藥一起吃嗎？")
    assert intent["query_objects"]
    assert [item["object"] for item in report["interaction_warnings"]] == ["降血壓藥物"]
