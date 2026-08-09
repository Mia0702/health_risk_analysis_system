"""迴歸測試：一般保健品／成分類別查詢（例如「魚油有哪些注意事項」「葉黃素
有什麼作用」）不得被誤判為需要品牌／產品名稱的特定產品查詢。

核心原則：
- product_retrieval_stage.status == "skipped"（語意萃取完全沒有辨識出任何
  品牌或產品名稱）且使用者確實提到某個成分／保健品概念時，屬於一般成分／
  保健品查詢，不得要求品牌／產品名稱。
- product_retrieval_stage.status == "not_found"（明確在問某個產品，只是
  查無資料）仍維持既有狀態 D「請補充品牌與產品名稱」行為，不受本輪影響。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from report_agent import generate_ingredient_report, _match_allergy_alerts
from templates import build_ingredient_flex


def _interaction_item(subject: str, obj: str, severity: str = "medium", description: str = "可能產生交互作用") -> dict:
    return {"subject": subject, "object": obj, "severity": severity, "description": description}


def _pipeline_result(
    *,
    raw_text: str,
    ingredient: str,
    product_status: str = "skipped",
    found_product: dict | None = None,
    potential_interactions: list[dict] | None = None,
) -> dict:
    potential_interactions = potential_interactions or []
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "entities": {"ingredients": [ingredient], "products": []},
                    "label_information": {"product_name": None, "brand_name": None},
                }
            }
        },
        "product_retrieval_stage": {
            "status": product_status,
            "source": "supabase" if product_status == "found" else None,
            "product": found_product if product_status == "found" else None,
            "query": {"brand_name": None, "product_name": None},
            "attempted_sources": [] if product_status == "skipped" else ["supabase(connected_no_match)"],
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial" if potential_interactions else "not_found",
            "result": {
                "query": {"subjects": [ingredient], "objects": [], "raw_text": raw_text},
                "interaction_results": potential_interactions,
                "potential_interactions": potential_interactions,
                "assessed_interactions": [],
                "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [],
                "confirmed_user_items": [],
                "negated_user_items": [],
                "requested_pair_items": [],
            },
            "error": None,
        },
    }


def _flex_text(flex: dict) -> str:
    def _walk(value):
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            out = []
            for v in value.values():
                out.extend(_walk(v))
            return out
        if isinstance(value, (list, tuple)):
            out = []
            for v in value:
                out.extend(_walk(v))
            return out
        return []

    return "\n".join(_walk(flex))


# ---------------------------------------------------------------------------
# 測項 1／3：一般成分查詢不要求品牌／產品名稱
# ---------------------------------------------------------------------------


def test_generic_fish_oil_precautions_does_not_require_product_name():
    """「魚油有哪些注意事項」不得因為沒有品牌／產品名稱而判資訊不足。"""
    potential = [
        _interaction_item("魚油", "紅麴", "high", "也具有抗凝血效果"),
        _interaction_item("魚油", "抗凝血劑", "medium", "可能影響凝血效果"),
    ]
    pipeline_result = _pipeline_result(raw_text="魚油有哪些注意事項", ingredient="魚油", potential_interactions=potential)

    report = generate_ingredient_report(pipeline_result)

    assert report["query_mode"] == "generic_ingredient"
    assert report["ingredient_name"] == "魚油"
    assert report["ingredient_display_state"] == "G"
    assert report["product_retrieval_status"] == "skipped"
    assert "本次未能辨識出明確的產品名稱" not in report["conclusion_text"]
    assert "請補充完整的品牌與產品名稱" not in report["conclusion_text"]


def test_generic_red_yeast_rice_precautions_does_not_require_product_name():
    """「紅麴有哪些注意事項」與魚油相同，不要求品牌。"""
    potential = [_interaction_item("紅麴", "Statin類降血脂西藥", "medium", "成分相似並用可能導致劑量過高")]
    pipeline_result = _pipeline_result(raw_text="紅麴有哪些注意事項", ingredient="紅麴", potential_interactions=potential)

    report = generate_ingredient_report(pipeline_result)

    assert report["query_mode"] == "generic_ingredient"
    assert report["ingredient_name"] == "紅麴"
    assert report["ingredient_display_state"] == "G"


# ---------------------------------------------------------------------------
# 測項 2：葉黃素功效查詢 skip product retrieval
# ---------------------------------------------------------------------------


def test_lutein_effect_query_skips_product_retrieval():
    """「葉黃素有什麼作用」：ingredient=葉黃素，product retrieval skipped，
    不要求 product name，直接查 ingredient evidence。
    """
    pipeline_result = _pipeline_result(raw_text="葉黃素有什麼作用", ingredient="葉黃素", potential_interactions=[])

    report = generate_ingredient_report(pipeline_result)

    assert report["product_retrieval_status"] == "skipped"
    assert report["query_mode"] == "generic_ingredient"
    assert report["ingredient_name"] == "葉黃素"
    assert report["product_identified"] is False


# ---------------------------------------------------------------------------
# 測項 4：特定品牌產品查詢仍走 product retrieval，不受影響
# ---------------------------------------------------------------------------


def test_specific_branded_fish_oil_still_uses_product_retrieval():
    """「大研生醫德國頂級魚油有哪些成分？」仍屬特定產品查詢，query_mode
    必須是 "product"，不得誤入一般成分查詢分支。
    """
    found_product = {
        "product_name": "德國頂級魚油",
        "brand_name": "大研生醫",
        "ingredients": ["FISH OIL", "GELATIN"],
        "health_food_permit_number": "衛部健食字第A00458號",
        "approved_health_claim_categories": ["調節血脂"],
        "approved_health_claim_text": "有助於調節血脂",
    }
    pipeline_result = _pipeline_result(
        raw_text="大研生醫德國頂級魚油有哪些成分",
        ingredient="魚油",
        product_status="found",
        found_product=found_product,
    )

    report = generate_ingredient_report(pipeline_result)

    assert report["query_mode"] == "product"
    assert report["product_retrieval_status"] == "found"
    assert report["ingredient_display_state"] in {"A", "B", "C", "F"}
    assert report["product_name"] == "德國頂級魚油"


# ---------------------------------------------------------------------------
# 測項 5：registration_query 對成分概念仍要求具體產品資訊（既有行為，
# 本輪未修改 generate_registration_report，僅作回歸確認）
# ---------------------------------------------------------------------------


def test_registration_query_requires_specific_product_when_needed():
    """「葉黃素有合法登記嗎」：不得宣稱葉黃素這個成分本身有產品許可證，
    應維持既有查無品牌／產品名稱時的資訊不足／查無紀錄行為。
    """
    from report_agent import generate_registration_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "葉黃素有合法登記嗎"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "entities": {"ingredients": ["葉黃素"], "products": []},
                    "label_information": {"product_name": None, "brand_name": None},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "skipped",
            "source": None,
            "product": None,
            "query": {"brand_name": None, "product_name": None},
            "attempted_sources": [],
        },
    }

    report = generate_registration_report(pipeline_result)
    full_text = str(report)

    assert "葉黃素" not in report.get("conclusion_text", "") or "許可證" not in report.get("conclusion_text", "")
    assert "已核可" not in report.get("conclusion_text", "")
    assert "合法" not in report.get("conclusion_text", "") or "查無" in report.get("conclusion_text", "") or "資訊不足" in full_text or "品牌" in full_text


# ---------------------------------------------------------------------------
# 測項 6：甲殼類過敏不得等同魚類過敏
# ---------------------------------------------------------------------------


def test_shellfish_allergy_does_not_equal_fish_allergy():
    """設定檔 allergies=["甲殼類"]，查詢魚油相關產品（已驗證成分含「魚油」）
    時，不得自動產生過敏警示——甲殼類不得推論為魚類／魚油過敏。
    """
    matches = _match_allergy_alerts(["甲殼類"], ["魚油"])
    assert matches == []

    matches_with_real_shellfish_ingredient = _match_allergy_alerts(["甲殼類"], ["甲殼素"])
    assert matches_with_real_shellfish_ingredient != []


# ---------------------------------------------------------------------------
# 測項 7：一般成分查詢卡不得顯示「未辨識產品名稱」
# ---------------------------------------------------------------------------


def test_generic_ingredient_report_does_not_show_missing_product_message():
    potential = [_interaction_item("魚油", "紅麴", "high", "也具有抗凝血效果")]
    pipeline_result = _pipeline_result(raw_text="魚油有哪些注意事項", ingredient="魚油", potential_interactions=potential)

    report = generate_ingredient_report(pipeline_result)
    flex = build_ingredient_flex(report)
    text = _flex_text(flex)

    assert "本次未能辨識出明確的產品名稱" not in text
    assert "您輸入的產品名稱" not in text
    assert "請補充完整的品牌與產品名稱" not in text
    assert "查詢成分" in text
    assert "魚油" in text


# ---------------------------------------------------------------------------
# 測項 8：查無成分證據時使用成分專屬文案，而非要求產品名稱
# ---------------------------------------------------------------------------


def test_missing_ingredient_evidence_uses_ingredient_specific_message():
    """知識庫真的查不到這個成分的資料時，顯示「目前知識庫中尚未找到足夠的
    『{ingredient}』相關可驗證資料」，而不是「請提供完整產品名稱」。
    """
    pipeline_result = _pipeline_result(raw_text="葉黃素有什麼作用", ingredient="葉黃素", potential_interactions=[])

    report = generate_ingredient_report(pipeline_result)
    flex = build_ingredient_flex(report)
    text = _flex_text(flex)

    assert report["ingredient_display_state"] == "H"
    assert "尚未找到足夠的" in report["conclusion_text"]
    assert "葉黃素" in report["conclusion_text"]
    assert "請提供完整產品名稱" not in text
    assert "本次未能辨識出明確的產品名稱" not in text
