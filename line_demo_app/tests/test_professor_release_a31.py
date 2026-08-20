"""Professor Release A3.1 — URL Source-Aware Semantic Merge & Link Default
Answer 迴歸測試。

新 P1：A3 把 main webpage 與所有 embedded-image ingredients 無條件 union，
導致網頁「推薦其他產品」的輪播／廣告區圖片（例如同時列出「德國頂級魚油」
「德國專利苦瓜胜肽」「Lutein」三種完全不同的產品）也被誤判成
「視易適葉黃素」自己的成分，污染了 final_summary_input.active_ingredients、
interaction lookup、ingredient-risk postback、view_product_data。

修法：source-aware target-product merge（見 report_agent.py
_is_embedded_image_eligible_for_target_ingredients()）——main webpage 永遠是
primary evidence；embedded image 只有符合 CASE A（product_name 與 target
一致）／CASE B（entities.products 只命中一個候選且正是 target）／CASE C
（沒有任何 product identity，但品牌與 target 一致且成分與 main webpage 有
overlap）才會被合併；只要明確包含其他產品身分，或同時命中 2 種以上不同
產品（多產品 promotional／carousel 圖），一律排除——same brand != same
product。Claims／evidence_mentions（page-level claim-analysis evidence）
維持頁面層級，不受 ingredient eligibility 影響（PRODUCT INGREDIENT SCOPE
和 PAGE CLAIM SCOPE 分開，見 semantic_result_merger.py 新增的每來源
products／brands 附加欄位）。

同時處理：純 URL（無額外文字問句）的 intent 可能被分類成 product_query，
本輪不修改 intent taxonomy，但呈現層在 input_type=="link" 時一律改用
URL-aware 的 generate_demo_report()／build_risk_report_flex()，不讓第一張
卡只回答「有沒有查到健康食品許可／登記」。

不修改 Neo4j、Supabase、HAS_EFFECT、Product Retrieval、Interaction engine、
Image flow、語意萃取 prompt、Compact Flex framework，不做 Multi-image
Bundle。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import main
from report_agent import (
    generate_demo_report,
    resolve_ingredient_evidence,
    has_sufficient_ingredient_data,
    build_ingredient_risk_view,
)
from templates import build_risk_report_flex


@pytest.fixture(autouse=True)
def _clean_analysis_context_store():
    analysis_context._reset_store_for_tests()
    yield
    analysis_context._reset_store_for_tests()


def _all_strings(value) -> list[str]:
    collected: list[str] = []
    if isinstance(value, str):
        collected.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            collected.extend(_all_strings(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            collected.extend(_all_strings(item))
    return collected


def _flex_text(flex: dict) -> str:
    return "\n".join(_all_strings(flex))


def _reply_capture():
    sent = []
    orig_text = main.reply_text
    orig_flex = main.reply_flex
    main.reply_text = lambda token, text: sent.append(("text", text))
    main.reply_flex = lambda token, alt, flex: sent.append(("flex", alt, flex))

    def _restore():
        main.reply_text = orig_text
        main.reply_flex = orig_flex

    return sent, _restore


# ---------------------------------------------------------------------------
# 大研生醫 Ground Truth fixture：main webpage（7 target 成分）＋ carousel
# embedded image（3 種不同其他產品、4 個不相關成分）。
# ---------------------------------------------------------------------------

_TARGET_INGREDIENTS = [
    "FloraGLO游離型葉黃素",
    "ZeaONE游離型玉米黃素",
    "MaquiBright智利酒果",
    "BS7山桑子萃取",
    "AstaZine蝦紅素",
    "亞麻仁油",
    "維生素E",
]


def _base_combined_semantic_result() -> dict:
    return {
        "combined_entities": {"products": [], "brands": [], "ingredients": []},
        "combined_claims": [
            {
                "source": "link_text",
                "claim": {
                    "claim_text": "28天高倍提升",
                    "claim_category": "health_benefit",
                    "certainty_level": "high",
                    "possible_red_flags": ["exaggeration"],
                },
            },
        ],
        "combined_evidence_mentions": [
            {
                "source": "link_text",
                "evidence": {"evidence_text": "眼科醫師推薦", "evidence_type": "expert_opinion", "possible_issue": "none"},
            },
        ],
        "combined_label_information": [
            {
                "source": "link_text",
                "label_information": {
                    "product_name": "視易適葉黃素",
                    "brand_name": "大研生醫",
                    "active_or_key_ingredients": list(_TARGET_INGREDIENTS),
                    "usage": "學齡兒童一天1顆；青少年、上班族、長青族一天1至2顆",
                    "net_content": "30粒",
                },
                "products": ["視易適葉黃素"],
                "brands": ["大研生醫"],
            }
        ],
    }


def _add_embedded_image(
    combined_semantic_result: dict,
    *,
    product_name=None,
    products=None,
    brand_name=None,
    brands=None,
    ingredients=None,
    image_url="https://example-brand-site.test/img_carousel.jpg",
    claim_text=None,
    evidence_mention=None,
):
    entry = {
        "source": "embedded_image",
        "image_url": image_url,
        "label_information": {
            "product_name": product_name,
            "brand_name": brand_name,
            "active_or_key_ingredients": ingredients or [],
        },
        "products": products or [],
        "brands": brands or [],
    }
    combined_semantic_result["combined_label_information"].append(entry)
    if claim_text:
        combined_semantic_result["combined_claims"].append(
            {
                "source": "embedded_image",
                "image_url": image_url,
                "claim": {
                    "claim_text": claim_text,
                    "claim_category": "health_benefit",
                    "certainty_level": "high",
                    "possible_red_flags": ["endorsement"],
                },
            }
        )
    if evidence_mention:
        combined_semantic_result["combined_evidence_mentions"].append(
            {
                "source": "embedded_image",
                "image_url": image_url,
                "evidence": {"evidence_text": evidence_mention, "evidence_type": "award", "possible_issue": "none"},
            }
        )
    return combined_semantic_result


def _pipeline_result(combined_semantic_result: dict, product_status: str = "not_found") -> dict:
    return {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example-brand-site.test/product/lutein"},
        "combined_semantic_result": combined_semantic_result,
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "query": {"brand_name": "大研生醫", "product_name": "視易適葉黃素"},
            "attempted_sources": ["neo4j_product(connected_no_match)"],
        },
    }


def _carousel_pipeline_result(product_status: str = "not_found") -> dict:
    combined = _base_combined_semantic_result()
    _add_embedded_image(
        combined,
        product_name=None,
        products=["德國頂級魚油", "德國專利苦瓜胜肽", "Lutein"],
        brand_name="大研生醫",
        brands=["大研生醫"],
        ingredients=["Fish Oil Concentrate", "Bitter Melon", "Cinnamon", "Lutein"],
        claim_text="德國頂級魚油 天然rTG高濃度魚油",
        evidence_mention="金石獎得獎產品",
    )
    return _pipeline_result(combined, product_status)


# ---------------------------------------------------------------------------
# 測項 1-2：main webpage target ingredients 保留；同一 target product 的
# embedded image 可以合併
# ---------------------------------------------------------------------------


def test_main_webpage_target_ingredients_retained():
    report = generate_demo_report(_carousel_pipeline_result())
    for ingredient in _TARGET_INGREDIENTS:
        assert ingredient in report["active_ingredients"]


def test_embedded_image_same_target_product_may_merge():
    combined = _base_combined_semantic_result()
    _add_embedded_image(
        combined,
        product_name="視易適葉黃素",
        products=["視易適葉黃素"],
        brand_name="大研生醫",
        ingredients=["輔酶Q10"],
    )
    report = generate_demo_report(_pipeline_result(combined))
    assert "輔酶Q10" in report["active_ingredients"]


# ---------------------------------------------------------------------------
# 測項 3-4：same brand different product、多產品 carousel 不得合併
# ---------------------------------------------------------------------------


def test_embedded_image_same_brand_different_product_must_not_merge():
    combined = _base_combined_semantic_result()
    _add_embedded_image(
        combined,
        product_name="德國頂級魚油",
        products=["德國頂級魚油"],
        brand_name="大研生醫",
        brands=["大研生醫"],
        ingredients=["Fish Oil Concentrate"],
    )
    report = generate_demo_report(_pipeline_result(combined))
    assert "Fish Oil Concentrate" not in report["active_ingredients"]
    assert "FloraGLO游離型葉黃素" in report["active_ingredients"]


def test_embedded_image_multi_product_carousel_must_not_merge():
    report = generate_demo_report(_carousel_pipeline_result())
    contaminants = ["Fish Oil Concentrate", "Bitter Melon", "Cinnamon", "Lutein"]
    for name in contaminants:
        assert name not in report["active_ingredients"]


# ---------------------------------------------------------------------------
# 測項 5-6：product=None + 品牌一致的 CASE C（overlap 才補、沒 overlap 不補）
# ---------------------------------------------------------------------------


def test_embedded_image_no_identity_same_brand_overlap_may_supplement():
    combined = _base_combined_semantic_result()
    _add_embedded_image(
        combined,
        product_name=None,
        products=[],
        brand_name="大研生醫",
        brands=["大研生醫"],
        ingredients=["FloraGLO游離型葉黃素", "輔酶Q10"],
    )
    report = generate_demo_report(_pipeline_result(combined))
    assert "輔酶Q10" in report["active_ingredients"]


def test_embedded_image_no_identity_same_brand_no_overlap_must_not_merge():
    combined = _base_combined_semantic_result()
    _add_embedded_image(
        combined,
        product_name=None,
        products=[],
        brand_name="大研生醫",
        brands=["大研生醫"],
        ingredients=["輔酶Q10"],
    )
    report = generate_demo_report(_pipeline_result(combined))
    assert "輔酶Q10" not in report["active_ingredients"]


# ---------------------------------------------------------------------------
# 測項 7-10：Fish Oil Concentrate／Bitter Melon／Cinnamon／carousel Lutein
# 全部排除
# ---------------------------------------------------------------------------


def test_fish_oil_concentrate_excluded_from_lutein_target():
    report = generate_demo_report(_carousel_pipeline_result())
    assert "Fish Oil Concentrate" not in report["active_ingredients"]


def test_bitter_melon_excluded():
    report = generate_demo_report(_carousel_pipeline_result())
    assert "Bitter Melon" not in report["active_ingredients"]


def test_cinnamon_excluded():
    report = generate_demo_report(_carousel_pipeline_result())
    assert "Cinnamon" not in report["active_ingredients"]


def test_carousel_lutein_excluded_if_only_from_unrelated_image():
    report = generate_demo_report(_carousel_pipeline_result())
    assert "Lutein" not in report["active_ingredients"]


# ---------------------------------------------------------------------------
# 測項 11-15：filtered target ingredients 用在所有下游 scope
# ---------------------------------------------------------------------------


def test_final_summary_input_only_target_ingredients():
    report = generate_demo_report(_carousel_pipeline_result())
    assert len(report["active_ingredients"]) == len(_TARGET_INGREDIENTS)


def test_interaction_evidence_only_target_ingredients():
    from report_agent import _extract_semantic_source, _extract_entities

    semantic_source = _extract_semantic_source(_carousel_pipeline_result())
    entities = _extract_entities(semantic_source)
    assert "Fish Oil Concentrate" not in entities.get("ingredients", [])
    assert "FloraGLO游離型葉黃素" in entities.get("ingredients", [])


def test_analysis_context_only_target_ingredients():
    pipeline_result = _carousel_pipeline_result()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert "Fish Oil Concentrate" not in context["semantic_ingredients"]
    assert "Bitter Melon" not in context["semantic_ingredients"]
    assert "Cinnamon" not in context["semantic_ingredients"]
    assert set(_TARGET_INGREDIENTS).issubset(set(context["semantic_ingredients"]))


def test_ingredient_risk_postback_only_target_ingredients():
    pipeline_result = _carousel_pipeline_result()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_1", "token")
    finally:
        restore()
    text = _flex_text(sent[0][2])
    assert "Fish Oil Concentrate" not in text
    assert "Bitter Melon" not in text
    assert "FloraGLO游離型葉黃素" in text


def test_view_product_data_only_target_ingredients():
    pipeline_result = _carousel_pipeline_result()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_product_data", analysis_id, "line_user_1", "token")
    finally:
        restore()
    text = _flex_text(sent[0][2])
    assert "Fish Oil Concentrate" not in text
    assert "Bitter Melon" not in text
    assert "Cinnamon" not in text
    assert "FloraGLO游離型葉黃素" in text


# ---------------------------------------------------------------------------
# 測項 16-18：main webpage identity 保留、DB not_found 不清空、
# same brand != same product
# ---------------------------------------------------------------------------


def test_main_webpage_identity_remains_retained():
    report = generate_demo_report(_carousel_pipeline_result())
    assert report["product_name"] == "視易適葉黃素"
    assert report["brand_name"] == "大研生醫"


def test_db_not_found_does_not_erase_semantic_identity():
    report = generate_demo_report(_carousel_pipeline_result(product_status="not_found"))
    assert report["product_identified"] is True
    assert report["identity_source"] == "webpage_semantic"


def test_same_brand_not_equal_same_product():
    combined = _base_combined_semantic_result()
    _add_embedded_image(
        combined,
        product_name="德國頂級魚油",
        products=["德國頂級魚油"],
        brand_name="大研生醫",
        ingredients=["Fish Oil Concentrate"],
    )
    report = generate_demo_report(_pipeline_result(combined))
    # 品牌相同不代表產品相同：目標身分仍是視易適葉黃素，成分不得混入。
    assert report["product_name"] == "視易適葉黃素"
    assert "Fish Oil Concentrate" not in report["active_ingredients"]


# ---------------------------------------------------------------------------
# 測項 19-21：page-level claim scope 與 ingredient scope 分離
# ---------------------------------------------------------------------------


def test_page_level_expert_endorsement_retained():
    report = generate_demo_report(_carousel_pipeline_result())
    all_endorsements = " ".join(report.get("endorsement_claims") or [])
    assert "眼科醫師推薦" in all_endorsements


def test_page_level_award_evidence_retained():
    """A3.2 更新：金石獎得獎產品的證據來自多產品 carousel 圖片本身（同一張圖
    同時列出「德國頂級魚油」「德國專利苦瓜胜肽」「Lutein」），依 A3.2 Task 4
    的 claim-scope 規則不再算 target product（視易適葉黃素）自己的證據，改
    歸類為 page_context_evidence_mentions（見
    report_agent.extract_claims_and_evidence_mentions() 的 page-context
    對應版本），不是直接消失——仍要能追蹤得到，只是不再顯示在
    report["endorsement_claims"]（target-scoped）裡。
    """
    from report_agent import _extract_semantic_source

    semantic_source = _extract_semantic_source(_carousel_pipeline_result())
    page_context_evidence_texts = " ".join(
        str(item.get("evidence_text") or "") for item in semantic_source.get("page_context_evidence_mentions", [])
    )
    assert "金石獎得獎產品" in page_context_evidence_texts
    report = generate_demo_report(_carousel_pipeline_result())
    all_endorsements = " ".join(report.get("endorsement_claims") or [])
    assert "金石獎得獎產品" not in all_endorsements


def test_other_product_ingredient_does_not_become_target_claim():
    report = generate_demo_report(_carousel_pipeline_result())
    all_claims = (report.get("main_claims") or []) + (report.get("other_claims") or [])
    for claim in all_claims:
        # 其他產品的宣稱內容如果出現，必須維持原樣（例如仍寫著「德國頂級
        # 魚油」），不得被改寫成暗示是視易適葉黃素自己的宣稱。
        if "德國頂級魚油" in claim:
            assert "視易適葉黃素" not in claim


# ---------------------------------------------------------------------------
# 測項 22-25：純 URL 預設呈現
# ---------------------------------------------------------------------------


def test_pure_url_with_risky_claims_uses_webpage_quick_check_primary():
    pipeline_result = _carousel_pipeline_result()
    message = main._build_outgoing_message(pipeline_result, "product_query", "line_user_1")
    assert message[0] == "flex"
    flex = message[2]
    text = _flex_text(flex)
    assert "網頁內容查證" in text or "網頁快速查證" in text
    assert "目前沒有查到相符的健康食品許可" not in text.split("\n")[0]


def test_pure_url_quick_check_answer_first():
    """一句話結論必須直接回答『這個頁面是否需要留意／查證』，不是先講一堆
    產品資訊細節使用者才看到答案。"""
    report = generate_demo_report(_carousel_pipeline_result())
    assert "查證" in report["conclusion_text"] or "宣稱" in report["conclusion_text"]
    flex = build_risk_report_flex(report)
    body_contents = flex["body"]["contents"]
    # 主卡第一個內容區塊（結論框）必須包含結論文字，不能是產品詳細資訊或
    # AI 分析摘要先出現。
    first_block_text = "\n".join(_all_strings(body_contents[0]))
    assert report["conclusion_text"] in first_block_text


def test_pure_url_top_risks_capped_at_three():
    combined = _base_combined_semantic_result()
    combined["combined_claims"] = [
        {
            "source": "link_text",
            "claim": {"claim_text": f"宣稱{i}", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": ["exaggeration"]},
        }
        for i in range(6)
    ]
    report = generate_demo_report(_pipeline_result(combined))
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    shown = sum(1 for i in range(6) if f"宣稱{i}" in text)
    assert shown <= 3


def test_pure_url_no_risk_page_remains_low_concern_not_hard_high_risk():
    combined = _base_combined_semantic_result()
    combined["combined_claims"] = []
    report = generate_demo_report(_pipeline_result(combined, product_status="found"))
    assert report["risk_level"] != "high"
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "多項宣稱需要進一步查證" not in text


# ---------------------------------------------------------------------------
# 測項 26：URL compact 字數預算不 regression
# ---------------------------------------------------------------------------


def test_url_compact_budget_not_regression():
    report = generate_demo_report(_carousel_pipeline_result())
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "AI 分析摘要" not in text
    assert len(text) <= 700


# ---------------------------------------------------------------------------
# 測項 27-32：既有功能無 regression
# ---------------------------------------------------------------------------


def test_interaction_not_regression():
    from report_agent import generate_interaction_report
    from templates import build_interaction_flex

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "combined_semantic_result": {"entities": {"ingredients": ["魚油", "紅麴"]}, "label_information": {}, "claims": []},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "success",
            "result": {
                "query": {"subjects": ["魚油"], "objects": ["紅麴"]},
                "assessed_interactions": [
                    {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "可能增加出血風險", "symptoms": "可能增加出血風險"}
                ],
            },
            "error": None,
        },
    }
    report = generate_interaction_report(pipeline_result)
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert "嚴重程度" not in text
    assert "需要留意：可能增加出血風險" in text


def test_image_not_regression():
    context = {
        "product_name": "金盞花葉黃素凍",
        "verified_ingredients": [],
        "ingredient_evidence": ["葉黃素", "玉米黃素"],
        "ingredient_evidence_source": "semantic_recognition",
    }
    assert has_sufficient_ingredient_data(context) is True
    view = build_ingredient_risk_view(context)
    assert "葉黃素" in view["ingredients_to_watch"]


def test_ucc_not_regression():
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "combined_semantic_result": {
            "label_information": {"product_name": "UCC咖啡", "brand_name": "UCC"},
            "entities": {},
            "claims": [],
        },
    }
    assert main._build_image_ordinary_food_notice(pipeline_result) is not None


def test_product_verification_not_regression():
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "dummy.jpg"},
        "combined_semantic_result": {
            "label_information": {"product_name": "測試產品", "brand_name": "測試品牌"},
            "entities": {},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    from report_agent import generate_product_query_report

    report = generate_product_query_report(pipeline_result)
    analysis_id = main._create_product_verification_analysis_context(pipeline_result, report, "product_query", "line_user_1")
    assert analysis_id is not None


def test_effect_not_regression():
    from report_agent import generate_effect_report

    pipeline_result = {
        "original_input": {"text": "紅麴有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["紅麴"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "found",
            "query_ingredient": "紅麴",
            "matched_ingredient_name": "紅麴",
            "effects": [{"name": "降低低密度膽固醇"}],
            "effect_count": 1,
            "source": "neo4j_ingredient_effect",
        },
    }
    report = generate_effect_report(pipeline_result)
    assert report["effect_status"] == "found"


def test_profile_not_regression():
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油會有什麼副作用嗎？"},
        "knowledge_retrieval_stage": {"enabled": True, "status": "disabled", "result": {}, "error": None},
        "user_profile_context": None,
    }
    report = generate_demo_report(pipeline_result)
    assert "profile_alert_section" in report
