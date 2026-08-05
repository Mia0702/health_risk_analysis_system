"""迴歸測試：圖片／語音／文字共用的 interaction context 判定與風險計分層
（report_agent.generate_demo_report()）。

核心原則：「查得到可能交互作用」不等於「使用者目前確實正在同時使用」。
本檔案測試 generate_demo_report() 如何消費 knowledge_retrieval_stage.result
裡的 interaction_context_status／potential_interactions／assessed_interactions
等欄位，三種輸入類型（text／image／speech）共用同一段程式碼，因此測試只需要
切換 pipeline_result["pipeline"]["input_type"]，不需要分別維護三套風險規則。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from report_agent import generate_demo_report


def _interaction_item(subject: str, obj: str, severity: str = "medium", description: str = "可能產生交互作用") -> dict:
    return {"subject": subject, "object": obj, "severity": severity, "description": description}


def _pipeline_result(
    input_type: str,
    raw_text: str,
    *,
    context_status: str,
    risk_scope: str,
    product_name: str = "魚油",
    potential: list[dict] | None = None,
    assessed: list[dict] | None = None,
    confirmed: list[dict] | None = None,
    confirmed_items: list[str] | None = None,
    negated_items: list[str] | None = None,
    pair_items: list[str] | None = None,
    mentioned_items: list[str] | None = None,
) -> dict:
    potential = potential or []
    assessed = assessed or []
    return {
        "pipeline": {"input_type": input_type},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": product_name, "brand_name": None},
                    "entities": {},
                }
            }
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial" if potential else "not_found",
            "result": {
                "query": {
                    "subjects": [product_name],
                    "objects": mentioned_items or pair_items or confirmed_items or [],
                    "raw_text": raw_text,
                },
                "interaction_results": potential,
                "potential_interactions": potential,
                "assessed_interactions": assessed,
                "confirmed_interactions": confirmed or [],
                "interaction_context_status": context_status,
                "interaction_risk_scope": risk_scope,
                "user_mentioned_items": mentioned_items or [],
                "confirmed_user_items": confirmed_items or [],
                "negated_user_items": negated_items or [],
                "requested_pair_items": pair_items or [],
            },
            "error": None,
        },
    }


# ---------------------------------------------------------------------------
# 共用邏輯（測項 1～10）
# ---------------------------------------------------------------------------


def test_product_only_potential_interactions_do_not_raise_risk_level():
    """測項 1／2：product_only 情境下，即使 potential_interactions 有 3 筆高
    嚴重度資料，也不得因此把 risk_level 拉到 high／medium，
    interaction_score_contribution 必須是 0。
    """
    potential = [
        _interaction_item("魚油", "紅麴", "high"),
        _interaction_item("魚油", "抗凝血劑", "high"),
        _interaction_item("魚油", "非類固醇抗發炎藥物(NSAIDs)", "high"),
    ]
    pipeline_result = _pipeline_result(
        "text", "魚油有什麼注意事項", context_status="product_only", risk_scope="informational", potential=potential
    )

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] not in {"high", "medium"}
    assert report["interaction_score_contribution"] == 0
    assert report["interaction_warnings"] == []
    assert report["potential_interaction_hints"]


def test_uncertain_score_contribution_is_zero():
    """測項 3：uncertain 情境下 interaction_score_contribution 必須是 0。"""
    pipeline_result = _pipeline_result(
        "speech", "我好像有吃紅……", context_status="uncertain", risk_scope="clarification_required"
    )

    report = generate_demo_report(pipeline_result)

    assert report["interaction_score_contribution"] == 0
    assert report["risk_level"] not in {"high", "medium"}


def test_pair_query_only_assesses_the_specified_pair():
    """測項 4／8：pair_query 只能分析使用者明確指定的搭配，資料庫查到的其他
    未提及搭配（例如魚油 x 抗凝血劑）不得一併計分。
    """
    assessed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "text",
        "魚油和紅麴可以一起吃嗎",
        context_status="pair_query",
        risk_scope="combination",
        assessed=assessed,
        pair_items=["紅麴"],
    )

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "medium"
    assert len(report["interaction_warnings"]) == 1
    assert report["interaction_warnings"][0]["object"] == "紅麴"
    assert all(item["object"] != "抗凝血劑" for item in report["interaction_warnings"])


def test_pair_query_does_not_produce_personal_risk_wording():
    """測項 5：pair_query 的文案主詞必須是「此搭配」／「同時使用時」，不得寫成
    「您正在使用」「您目前有高風險」等個人化斷言。
    """
    assessed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "text",
        "魚油和紅麴可以一起吃嗎",
        context_status="pair_query",
        risk_scope="combination",
        assessed=assessed,
        pair_items=["紅麴"],
    )

    report = generate_demo_report(pipeline_result)
    section = report["interaction_section"]

    # 規格書要求的固定文案本身會用「不代表您目前一定正在同時使用」來提醒使用者
    # 這不是使用者目前正在使用，因此不能用「您目前」這種粗略字串來禁用，
    # 要檢查的是「斷言使用者目前正在使用」的肯定語氣，而不是這句提醒本身。
    assert section["title"] == "搭配風險分析"
    assert "您正在使用" not in section["summary"]
    assert "您目前有" not in section["summary"]
    assert "不代表您目前一定正在同時使用" in section["summary"]
    assert all("您正在使用" not in item and "您目前有" not in item for item in section["items"])


def test_confirmed_co_use_creates_confirmed_interactions():
    """測項 6：只有 confirmed_co_use 才可以建立 confirmed_interactions。"""
    confirmed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "text",
        "我正在吃魚油和紅麴",
        context_status="confirmed_co_use",
        risk_scope="personal",
        assessed=confirmed,
        confirmed=confirmed,
        confirmed_items=["紅麴"],
    )

    report = generate_demo_report(pipeline_result)

    assert report["confirmed_interactions"] == confirmed
    assert report["interaction_section"]["title"] == "使用安全提醒"


def test_confirmed_co_use_only_assesses_confirmed_items():
    """測項 7：confirmed_co_use 只評估已確認的項目，即使 potential_interactions
    裡還有其他使用者未確認的搭配。
    """
    potential = [
        _interaction_item("魚油", "紅麴", "medium"),
        _interaction_item("魚油", "抗凝血劑", "high"),
    ]
    assessed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "text",
        "我正在吃魚油和紅麴",
        context_status="confirmed_co_use",
        risk_scope="personal",
        potential=potential,
        assessed=assessed,
        confirmed=assessed,
        confirmed_items=["紅麴"],
    )

    report = generate_demo_report(pipeline_result)

    assert len(report["interaction_warnings"]) == 1
    assert report["interaction_warnings"][0]["object"] == "紅麴"
    assert report["risk_level"] == "medium"


def test_negated_items_are_not_confirmed_user_items():
    """測項 9：否定語句（我沒有吃紅麴）不得讓紅麴出現在 confirmed_user_items。"""
    pipeline_result = _pipeline_result(
        "text",
        "我沒有吃紅麴，只吃魚油",
        context_status="product_only",
        risk_scope="informational",
        negated_items=["紅麴"],
    )

    report = generate_demo_report(pipeline_result)

    assert report["negated_user_items"] == ["紅麴"]
    assert report["confirmed_user_items"] == []
    assert "紅麴" not in report["confirmed_user_items"]


def test_hypothetical_statement_is_pair_query_not_confirmed():
    """測項 10：假設語句（如果我吃紅麴呢）只能是 pair_query，不能被判為
    confirmed_co_use。
    """
    pipeline_result = _pipeline_result(
        "text", "如果我吃紅麴呢", context_status="pair_query", risk_scope="combination", pair_items=["紅麴"]
    )

    report = generate_demo_report(pipeline_result)

    assert report["interaction_context_status"] == "pair_query"
    assert report["confirmed_user_items"] == []


# ---------------------------------------------------------------------------
# 圖片（測項 11～14）
# ---------------------------------------------------------------------------


def test_image_pure_product_photo_not_high_risk_from_potential_interactions():
    """測項 11：只有魚油正面圖片（OCR 只看到產品本身）時，即使資料庫查得到
    多筆潛在交互作用，也不得判高風險。
    """
    potential = [
        _interaction_item("魚油", "紅麴", "high"),
        _interaction_item("魚油", "抗凝血劑", "high"),
        _interaction_item("魚油", "非類固醇抗發炎藥物(NSAIDs)", "high"),
    ]
    pipeline_result = _pipeline_result(
        "image",
        "大研生醫超臨界頂級魚油 主要成分：魚油",
        context_status="product_only",
        risk_scope="informational",
        potential=potential,
        product_name="大研生醫超臨界頂級魚油",
    )

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] not in {"high", "medium"}
    assert report["interaction_section"]["title"] == "需要補充使用資訊"
    assert "建議謹慎評估，內容含有較高風險的宣稱或交互作用。" != report["conclusion_text"]


def test_image_product_only_goes_into_observed_products_not_confirmed():
    """測項 12：圖片辨識出的產品只能放入 observed_products，不得直接放入
    confirmed_user_items。
    """
    pipeline_result = _pipeline_result(
        "image",
        "大研生醫超臨界頂級魚油",
        context_status="product_only",
        risk_scope="informational",
        product_name="大研生醫超臨界頂級魚油",
    )

    report = generate_demo_report(pipeline_result)

    assert report["observed_products"] == ["大研生醫超臨界頂級魚油"]
    assert report["confirmed_user_items"] == []


def test_image_context_can_reach_pair_query_when_combined_text_available():
    """測項 13：圖片辨識到產品後，使用者補充「我也有吃紅麴，這個可以一起吃嗎」
    時，共用的 interaction context 判定必須能得出 pair_query（沿用同一套
    classify_interaction_context，不建立圖片專用規則）。
    """
    assessed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "image",
        "我也有吃紅麴，這個可以一起吃嗎",
        context_status="pair_query",
        risk_scope="combination",
        assessed=assessed,
        pair_items=["紅麴"],
        product_name="大研生醫超臨界頂級魚油",
    )

    report = generate_demo_report(pipeline_result)

    assert report["interaction_context_status"] == "pair_query"
    assert report["interaction_section"]["title"] == "搭配風險分析"


def test_image_alone_cannot_prove_confirmed_use():
    """測項 14：圖片本身不能證明使用者正在服用產品，只辨識到產品時
    confirmed_user_items 必須是空的。
    """
    pipeline_result = _pipeline_result(
        "image", "大研生醫超臨界頂級魚油", context_status="product_only", risk_scope="informational"
    )

    report = generate_demo_report(pipeline_result)

    assert report["confirmed_user_items"] == []
    assert report["interaction_context_status"] != "confirmed_co_use"


# ---------------------------------------------------------------------------
# 語音（測項 15～19）
# ---------------------------------------------------------------------------


def test_speech_help_check_is_product_only():
    """測項 15：「幫我看看這個魚油安不安全」為 product_only。"""
    pipeline_result = _pipeline_result(
        "speech", "幫我看看這個魚油安不安全", context_status="product_only", risk_scope="informational"
    )
    report = generate_demo_report(pipeline_result)
    assert report["interaction_context_status"] == "product_only"
    assert report["interaction_score_contribution"] == 0


def test_speech_pair_question_is_pair_query():
    """測項 16：「魚油和紅麴可以一起吃嗎」為 pair_query。"""
    assessed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "speech",
        "魚油和紅麴可以一起吃嗎",
        context_status="pair_query",
        risk_scope="combination",
        assessed=assessed,
        pair_items=["紅麴"],
    )
    report = generate_demo_report(pipeline_result)
    assert report["interaction_context_status"] == "pair_query"
    assert report["interaction_section"]["title"] == "搭配風險分析"


def test_speech_confirmed_statement_is_confirmed_co_use():
    """測項 17：「我正在吃魚油和紅麴」為 confirmed_co_use。"""
    confirmed = [_interaction_item("魚油", "紅麴", "medium")]
    pipeline_result = _pipeline_result(
        "speech",
        "我現在有吃魚油和紅麴",
        context_status="confirmed_co_use",
        risk_scope="personal",
        assessed=confirmed,
        confirmed=confirmed,
        confirmed_items=["紅麴"],
    )
    report = generate_demo_report(pipeline_result)
    assert report["interaction_context_status"] == "confirmed_co_use"
    assert report["confirmed_interactions"] == confirmed


def test_speech_uncertain_transcript_is_uncertain():
    """測項 18：不確定的 STT 內容（「我好像有吃紅……」）為 uncertain。"""
    pipeline_result = _pipeline_result(
        "speech", "我好像有吃紅……", context_status="uncertain", risk_scope="clarification_required"
    )
    report = generate_demo_report(pipeline_result)
    assert report["interaction_context_status"] == "uncertain"
    assert report["interaction_score_contribution"] == 0


def test_speech_and_text_share_the_same_scoring_function():
    """測項 19：語音不得使用另一套獨立風險規則——同樣的 context_status／
    assessed_interactions 輸入，text 與 speech 兩種 input_type 產生的
    risk_level／interaction_score_contribution 必須完全一致。
    """
    confirmed = [_interaction_item("魚油", "紅麴", "high")]
    text_result = generate_demo_report(
        _pipeline_result(
            "text",
            "我正在吃魚油和紅麴",
            context_status="confirmed_co_use",
            risk_scope="personal",
            assessed=confirmed,
            confirmed=confirmed,
            confirmed_items=["紅麴"],
        )
    )
    speech_result = generate_demo_report(
        _pipeline_result(
            "speech",
            "我現在有吃魚油和紅麴",
            context_status="confirmed_co_use",
            risk_scope="personal",
            assessed=confirmed,
            confirmed=confirmed,
            confirmed_items=["紅麴"],
        )
    )

    assert text_result["risk_level"] == speech_result["risk_level"] == "high"
    assert text_result["interaction_score_contribution"] == speech_result["interaction_score_contribution"]


# ---------------------------------------------------------------------------
# 文字（測項 20～22）
# ---------------------------------------------------------------------------


def test_text_precaution_question_is_product_only():
    """測項 20：「魚油有什麼注意事項」為 product_only，只提供一般提醒，不得
    判定使用者目前高風險。
    """
    pipeline_result = _pipeline_result(
        "text", "魚油有什麼注意事項", context_status="product_only", risk_scope="informational"
    )
    report = generate_demo_report(pipeline_result)
    assert report["interaction_context_status"] == "product_only"
    assert report["risk_level"] not in {"high", "medium"}


def test_text_negation_does_not_form_confirmed_interaction():
    """測項 21：「我沒有吃紅麴，只吃魚油」不得形成魚油 x 紅麴 confirmed
    interaction。
    """
    pipeline_result = _pipeline_result(
        "text",
        "我沒有吃紅麴，只吃魚油",
        context_status="product_only",
        risk_scope="informational",
        negated_items=["紅麴"],
    )
    report = generate_demo_report(pipeline_result)
    assert report["confirmed_interactions"] == []
    assert report["interaction_warnings"] == []


def test_text_hypothetical_is_pair_query_not_confirmed():
    """測項 22：「如果我吃紅麴呢」為 pair_query，不是 confirmed_co_use。"""
    pipeline_result = _pipeline_result(
        "text", "如果我吃紅麴呢", context_status="pair_query", risk_scope="combination", pair_items=["紅麴"]
    )
    report = generate_demo_report(pipeline_result)
    assert report["interaction_context_status"] == "pair_query"


# ---------------------------------------------------------------------------
# 回歸保護（測項 23～25）
# ---------------------------------------------------------------------------


def test_explicit_high_risk_claim_still_raises_overall_risk_in_product_only_context():
    """測項 23：即使 interaction_context_status = product_only，明確的高風險
    宣稱（例如「根治」）仍必須讓整體風險維持 high，且證據要能追溯到宣稱本身。
    """
    pipeline_result = _pipeline_result(
        "image", "本產品可以根治糖尿病", context_status="product_only", risk_scope="informational"
    )
    pipeline_result["semantic_extraction_stage"]["semantic_result"]["extracted_information"]["claims"] = [
        {
            "claim_text": "本產品可以根治糖尿病",
            "claim_category": "disease_treatment",
            "certainty_level": "absolute",
            "claimed_effect": "根治糖尿病",
            "possible_red_flags": ["medical_treatment_claim"],
        }
    ]

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    assert "疾病治療" in "".join(report["risk_signals"])


def test_confirmed_co_use_with_high_severity_still_shows_personal_warning():
    """測項 25：使用者已確認同時使用時，仍可正常顯示個人化警示（不因本輪
    修正而被誤蓋掉）。
    """
    confirmed = [_interaction_item("魚油", "抗凝血劑", "high", "可能影響凝血效果")]
    pipeline_result = _pipeline_result(
        "text",
        "我同時服用魚油跟抗凝血藥",
        context_status="confirmed_co_use",
        risk_scope="personal",
        assessed=confirmed,
        confirmed=confirmed,
        confirmed_items=["抗凝血劑"],
    )

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    assert report["interaction_section"]["title"] == "使用安全提醒"
    assert report["interaction_section"]["items"]
