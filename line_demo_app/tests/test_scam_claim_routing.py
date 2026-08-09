"""P0 迴歸測試：明確詐騙／可疑廣告詢問不得被 product_query 搶走 primary intent。

真實 LINE 重現案例：
「我在 LINE 群組看到『血管清道夫魚油王』，說吃三天就能降血壓、清血管，
還有名醫推薦，今天最後一天買一送一，這是真的嗎？會不會是詐騙？」

核心原則（ENTITY ≠ INTENT）：句子裡出現的產品名稱只是廣告中提到的
verification target，不是 primary intent；只要句子本身在明確詢問「是不是
詐騙／這廣告可信嗎」，就必須以 claim_analysis_query（詐騙／可疑廣告查證）
為 primary intent，不可以因為辨識到 product_name 就改判成 product_query。
"""

from line_demo_app.intent_classifier import classify_intent
from line_demo_app.report_agent import generate_demo_report, _detect_scam_signals
from line_demo_app.templates import build_risk_report_flex


REAL_REPRO_TEXT = (
    "我在LINE群組看到『血管清道夫魚油王』，"
    "說吃三天就能降血壓、清血管，"
    "還有名醫推薦，今天最後一天買一送一，"
    "這是真的嗎？會不會是詐騙？"
)


def _pipeline_result(
    text: str,
    claims: list[dict],
    product_status: str = "not_found",
    product_name: str = "血管清道夫魚油王",
) -> dict:
    """組出最小可用的 pipeline_result，結構對齊真實 research_pipeline 輸出
    （見 report_agent.py 的 _extract_original_text／_collect_claims／
    _extract_product_retrieval_stage），不需要真的呼叫 GPT／Supabase。
    """
    return {
        "original_input": {"text": text},
        "pipeline": {"input_type": "text"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "entities": {"products": [product_name], "ingredients": ["魚油"]},
                    "claims": claims,
                    "evidence_mentions": [
                        {
                            "evidence_text": "名醫推薦",
                            "evidence_type": "expert_endorsement",
                            "possible_issue": "missing_source",
                        }
                    ],
                    "label_information": {"product_name": product_name, "brand_name": None},
                }
            }
        },
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "query": {"brand_name": None, "product_name": product_name},
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }


_REAL_CLAIMS = [
    {
        "claim_text": "吃三天就能降低血壓、清理血管",
        "subject": "血管清道夫魚油王",
        "claimed_effect": "宣稱三天內可降低血壓並清理血管",
        "claim_category": "disease_treatment",
        "certainty_level": "strong",
        "possible_red_flags": ["absolute_effect_claim", "medical_treatment_claim"],
    },
    {
        "claim_text": "有名醫推薦",
        "subject": "血管清道夫魚油王",
        "claimed_effect": "宣稱有名醫推薦",
        "claim_category": "general_promotion",
        "certainty_level": "moderate",
        "possible_red_flags": ["celebrity_or_expert_authority_claim"],
    },
    {
        "claim_text": "今天最後一天買一送一",
        "subject": "血管清道夫魚油王",
        "claimed_effect": "宣稱限時促銷、今天最後一天買一送一",
        "claim_category": "general_promotion",
        "certainty_level": "strong",
        "possible_red_flags": ["unsupported_certainty"],
    },
]


# ---------------------------------------------------------------------------
# 1. 明確詐騙疑問句必須蓋過 product_query
# ---------------------------------------------------------------------------


def test_explicit_scam_question_overrides_product_query():
    intent = classify_intent("血管清道夫魚油王會不會是詐騙？")
    assert intent == "claim_analysis_query"
    assert intent != "product_query"


def test_real_line_repro_message_is_claim_analysis_not_product_query():
    intent = classify_intent(REAL_REPRO_TEXT)
    assert intent == "claim_analysis_query"
    assert intent != "product_query"


# ---------------------------------------------------------------------------
# 2. 產品名稱只作為 verification target，不覆蓋 primary intent
# ---------------------------------------------------------------------------


def test_scam_query_with_product_name_keeps_product_as_verification_target():
    pipeline_result = _pipeline_result(REAL_REPRO_TEXT, _REAL_CLAIMS)
    report = generate_demo_report(pipeline_result)

    assert report["is_scam_signal"] is True
    # 產品名稱仍要被辨識出來，但只出現在 verification_result 裡，
    # 不能因此讓報告改走產品查詢卡（is_scam_signal 仍為 True）。
    assert report["scam_verification_result"]["product_name"] == "血管清道夫魚油王"


# ---------------------------------------------------------------------------
# 3~6：可疑宣稱／可疑話術訊號偵測
# ---------------------------------------------------------------------------


def test_three_day_blood_pressure_claim_detected():
    suspicious_claims, _ = _detect_scam_signals("吃三天就能降血壓")
    assert any("快速療效" in item["note"] for item in suspicious_claims)


def test_clear_blood_vessel_claim_detected():
    suspicious_claims, _ = _detect_scam_signals("這個產品可以清血管")
    assert any("血管" in item["note"] for item in suspicious_claims)


def test_doctor_endorsement_detected():
    _, sales_tactics = _detect_scam_signals("還有名醫推薦")
    assert any(item["text"] == "名醫推薦" for item in sales_tactics)


def test_limited_time_sales_tactic_detected():
    _, sales_tactics = _detect_scam_signals("今天最後一天限時優惠")
    tactic_texts = [item["text"] for item in sales_tactics]
    assert "今天最後一天" in tactic_texts
    assert "限時優惠" in tactic_texts


# ---------------------------------------------------------------------------
# 7. 促銷本身不等於詐騙
# ---------------------------------------------------------------------------


def test_promotion_alone_does_not_confirm_fraud():
    _, sales_tactics = _detect_scam_signals("今天買一送一")
    assert len(sales_tactics) == 1
    assert "促銷本身不等於詐騙" in sales_tactics[0]["note"]


# ---------------------------------------------------------------------------
# 8. 查無產品資料 ≠ 已確認詐騙
# ---------------------------------------------------------------------------


def test_product_not_found_does_not_equal_confirmed_scam():
    pipeline_result = _pipeline_result(REAL_REPRO_TEXT, _REAL_CLAIMS, product_status="not_found")
    report = generate_demo_report(pipeline_result)

    message = report["scam_verification_result"]["message"]
    assert "查無資料不代表已確認為詐騙" in message
    assert "已確認為詐騙" not in message.replace("查無資料不代表已確認為詐騙", "")
    assert report["scam_verification_result"]["verification_status"] == "not_found"


# ---------------------------------------------------------------------------
# 9. primary intent 為 scam 時使用詐騙警示卡（不是產品查詢卡）
# ---------------------------------------------------------------------------


def test_scam_primary_intent_uses_scam_flex():
    pipeline_result = _pipeline_result(REAL_REPRO_TEXT, _REAL_CLAIMS)
    report = generate_demo_report(pipeline_result)
    flex = build_risk_report_flex(report)

    assert flex["header"]["contents"][0]["text"] == "詐騙／可疑廣告警示"
    assert flex["header"]["contents"][0]["text"] != "產品查詢"
    assert flex["header"]["contents"][0]["text"] != "保健食品風險分析報告"


# ---------------------------------------------------------------------------
# 10. 產品查證結果必須內嵌進 scam report，作為其中一項 evidence
# ---------------------------------------------------------------------------


def test_product_lookup_result_embedded_in_scam_report():
    pipeline_result = _pipeline_result(REAL_REPRO_TEXT, _REAL_CLAIMS)
    report = generate_demo_report(pipeline_result)

    verification = report["scam_verification_result"]
    assert verification["product_name"] == "血管清道夫魚油王"
    assert verification["attempted_sources"] == [
        "supabase(connected_no_match)",
        "neo4j(connected_no_match)",
        "tfda(connected_no_match)",
    ]
    assert len(verification["source_details"]) == 3


# ---------------------------------------------------------------------------
# 11. 正常產品／成分／登記查詢不得被破壞
# ---------------------------------------------------------------------------


def test_normal_product_query_still_uses_product_card():
    assert classify_intent("血管清道夫魚油王是哪個品牌？") == "product_query"


def test_specific_product_ingredient_query_unchanged():
    assert classify_intent("大研生醫德國頂級魚油有哪些成分？") == "ingredient_query"


def test_specific_product_registration_query_unchanged():
    assert classify_intent("大研生醫德國頂級魚油有合法登記嗎？") == "registration_query"


def test_scam_advertisement_claim_analysis():
    assert classify_intent("這個魚油廣告說三天降血壓，是真的嗎？") == "claim_analysis_query"


# ---------------------------------------------------------------------------
# 12. Generic Ingredient Fix 不得退步
# ---------------------------------------------------------------------------


def test_generic_ingredient_queries_unchanged():
    assert classify_intent("魚油有哪些注意事項？") == "ingredient_query"
    assert classify_intent("葉黃素有什麼作用？") == "effect_query"
    assert classify_intent("紅麴有哪些注意事項？") == "ingredient_query"


# ---------------------------------------------------------------------------
# 完整真實重現案例：一次驗證所有必要條件
# ---------------------------------------------------------------------------


def test_full_real_repro_case_end_to_end():
    intent = classify_intent(REAL_REPRO_TEXT)
    assert intent != "product_query"
    assert intent == "claim_analysis_query"

    pipeline_result = _pipeline_result(REAL_REPRO_TEXT, _REAL_CLAIMS)
    report = generate_demo_report(pipeline_result)

    assert report["is_scam_signal"] is True
    assert report["scam_verification_result"]["product_name"] == "血管清道夫魚油王"
    assert len(report["scam_suspicious_claims"]) >= 1
    tactic_texts = [item["text"] for item in report["scam_sales_tactics"]]
    assert "名醫推薦" in tactic_texts or "今天最後一天" in tactic_texts
    assert report["scam_verification_result"]["verification_status"] == "not_found"
    # 允許的措辭是「不代表已確認為詐騙」（明確否定句），不得出現獨立的
    # 「這就是詐騙」「已確認為詐騙」肯定句型。
    message = report["scam_verification_result"]["message"]
    assert "查無資料不代表已確認為詐騙" in message
    assert "這就是詐騙" not in message
    assert "已確認為詐騙" not in message.replace("查無資料不代表已確認為詐騙", "")

    flex = build_risk_report_flex(report)
    assert flex["header"]["contents"][0]["text"] == "詐騙／可疑廣告警示"
