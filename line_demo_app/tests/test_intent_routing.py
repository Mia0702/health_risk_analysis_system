import json

from knowledge_retrieval.src.health_food_product_query import query_health_food_product
from line_demo_app.intent_classifier import classify_user_intent, should_show_interactions, should_show_risk_level
from line_demo_app.report_agent import generate_demo_report
from line_demo_app.templates import build_flex_for_report


def flex_text(report):
    return json.dumps(build_flex_for_report(report), ensure_ascii=False)


def product_pipeline(text):
    intent = classify_user_intent(text)
    product_result = query_health_food_product(product_name="魚油", max_results=30)
    return {
        "original_input": {"text": text}, "pipeline": {"input_type": "text"},
        "intent_stage": {"status": "success", "result": intent},
        "product_query_stage": {"status": "success", "result": product_result},
        "knowledge_retrieval_stage": {"status": "partial", "result": {"interaction_results": [
            {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "irrelevant"}]}}
    }


def test_case_1_product_brand_has_no_risk_or_interactions():
    pipeline = product_pipeline("請給我魚油的品牌")
    intent, report = pipeline["intent_stage"]["result"], generate_demo_report(pipeline)
    text = flex_text(report)
    assert intent["intent_type"] == "product_query"
    assert not intent["display_flags"]["show_risk_level"]
    assert not intent["display_flags"]["show_interactions"]
    for forbidden in ["風險等級", "食藥／保健品交互作用", "魚油 × 紅麴"]: assert forbidden not in text
    for expected in ["保健食品產品查詢", "輸入內容分析", "產品名稱", "申請商", "證況", "資料來源"]: assert expected in text


def test_case_2_product_with_ingredients_sets_flag_without_risk():
    pipeline = product_pipeline("魚油有哪些品牌，成分有哪些？")
    intent, report = pipeline["intent_stage"]["result"], generate_demo_report(pipeline)
    text = flex_text(report)
    assert intent["intent_type"] == "product_query"
    assert intent["include_ingredients"] is True
    assert "主要成分" in text
    assert "風險等級" not in text and "食藥／保健品交互作用" not in text


def test_case_3_registration_uses_status_not_risk_level():
    pipeline = product_pipeline("這個魚油有登記在案嗎？")
    report = generate_demo_report(pipeline)
    text = flex_text(report)
    assert report["intent_type"] == "registration_query"
    assert "登記狀態" in text
    assert "風險等級" not in text and "食藥／保健品交互作用" not in text


def interaction_pipeline(text):
    intent = classify_user_intent(text)
    interactions = [{"subject": "魚油", "object": f"其他項目{i}", "severity": "low", "reason_mechanism": "一般提醒"} for i in range(12)]
    interactions.append({"subject": "魚油", "object": "抗凝血劑", "severity": "medium", "reason_mechanism": "可能影響凝血效果", "recommendation": "建議使用前諮詢醫師或藥師"})
    return {"pipeline": {"input_type": "text"}, "intent_stage": {"status": "success", "result": intent}, "knowledge_retrieval_stage": {"status": "partial", "result": {"interaction_results": interactions}}}


def test_case_4_interaction_shows_risk_and_not_products():
    report = generate_demo_report(interaction_pipeline("魚油不能和什麼一起吃？"))
    text = flex_text(report)
    assert report["intent_type"] == "interaction_query"
    assert "風險等級" in text and "交互作用對象" in text
    assert "申請商" not in text


def test_case_5_exact_interaction_object_is_first_and_limited():
    report = generate_demo_report(interaction_pipeline("我正在吃抗凝血劑，可以吃魚油嗎？"))
    assert report["interaction_query_mode"] == "specific_pair"
    assert len(report["interaction_warnings"]) == 1
    assert report["interaction_warnings"][0]["object"] == "抗凝血劑"


def test_case_6_claim_analysis_ignores_interactions():
    text = "這個產品宣稱可以根治糖尿病，是真的嗎？"
    intent = classify_user_intent(text)
    pipeline = {
        "original_input": {"text": text}, "pipeline": {"input_type": "text"},
        "intent_stage": {"status": "success", "result": intent},
        "combined_semantic_result": {"claims": [{"claim_text": text, "claim_category": "disease_treatment", "possible_red_flags": ["medical_treatment_claim"]}]},
        "claim_detection_stage": {"status": "found", "result": {"matches": [{"keyword": "根治", "risk_level": "high", "category": "疾病治療", "reason": "涉及疾病治療宣稱", "risk_weight": 40}]}},
        "knowledge_retrieval_stage": {"status": "partial", "result": {"interaction_results": [{"subject": "魚油", "object": "紅麴", "severity": "high"}]}}
    }
    report = generate_demo_report(pipeline)
    rendered = flex_text(report)
    assert report["intent_type"] == "claim_analysis" and should_show_risk_level(report["intent_type"])
    assert not should_show_interactions(report["intent_type"])
    assert "可疑宣稱" in rendered and "食藥／保健品交互作用" not in rendered and "魚油 × 紅麴" not in rendered
