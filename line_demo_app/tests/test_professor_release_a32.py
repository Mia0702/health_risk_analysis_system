"""Professor Release A3.2 — Target-Scoped Claims Guard 迴歸測試。

新 P1（A3.1 之後）：ingredient contamination 已修好，但 CLAIMS 仍然是
all-source union——embedded image 的 claims 全部無條件併入
target_scoped_claims，導致真實大研生醫案例中一張完全沒有 product identity
的純品牌／醫師代言 Banner（brand=大研生醫, product=None，claims：協助微胖／
幫你減重／體重管理／調整體質／提升代謝／醫師推薦）被誤判成「視易適葉黃素」
自己的宣稱，讓 final_summary_input.claim_categories 出現 weight_loss、
risk_reason 出現「調整體質」「醫療效能」，但這些內容其實跟目前查詢的產品
無關（source-scope contamination）。

修法：TARGET PRODUCT CLAIM SCOPE 與 PAGE CONTEXT CLAIM SCOPE 分開（見
report_agent.py::_normalize_combined_semantic_source() 內的
_is_embedded_image_claim_eligible_for_target()）——沿用 A3.1 已建立的
target identity／embedded source products／brands／eligibility 判斷
（CASE A／B：明確是同一個 target product 才合併；Task 4：明確命中其他
產品，或同時命中 2 種以上不同產品，一律排除，即使品牌相同）；CASE C 對
claims 改成「SOURCE + SUBJECT」版本——完全沒有 product identity 的圖片，
只有 claim 文字本身明確提到 target product 名稱或任一 target ingredient
名稱，才算 target-scoped，不是「同品牌就算」。Risk Analysis（claims／
claim_categories／possible_red_flags／exaggeration detection）只使用
target_scoped_claims；page_context_claims 保留供 Detailed Analysis 的
「頁面其他宣傳元素」區塊使用（最多 3 項，附上「未確認是針對目前產品」
聲明），不進風險判定。

不修改 risk scoring、Product Retrieval、Neo4j、Supabase、HAS_EFFECT、
Image flow、Interaction engine、semantic extraction prompt、Compact Flex
架構，不做 Multi-image Bundle。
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
    _extract_semantic_source,
    has_sufficient_ingredient_data,
    build_ingredient_risk_view,
)
from templates import build_risk_report_flex, build_url_detailed_analysis_flex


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


# ---------------------------------------------------------------------------
# 大研生醫 Ground Truth fixture：main webpage（target claims）＋ EMBEDDED A
# （其他產品：德國頂級魚油）＋ EMBEDDED B（純品牌／醫師代言 Banner，無
# product identity）。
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


def _claim(text, category="health_benefit", flags=None):
    return {"claim_text": text, "claim_category": category, "certainty_level": "high", "possible_red_flags": flags or []}


def _full_fixture(product_status: str = "not_found") -> dict:
    combined = {
        "combined_entities": {"products": [], "brands": [], "ingredients": []},
        "combined_claims": [
            {"source": "link_text", "claim": _claim("FloraGLO 28天高倍提升")},
            {"source": "link_text", "claim": _claim("水潤明亮190%")},
            {"source": "link_text", "claim": _claim("10:2黃金比例")},
            {"source": "link_text", "claim": _claim("視易適葉黃素榮獲眼科醫師推薦", flags=["endorsement"])},
        ],
        "combined_evidence_mentions": [
            {
                "source": "link_text",
                "evidence": {"evidence_text": "眼科醫師推薦", "evidence_type": "expert_opinion", "possible_issue": "none"},
            }
        ],
        "combined_label_information": [
            {
                "source": "link_text",
                "label_information": {
                    "product_name": "視易適葉黃素",
                    "brand_name": "大研生醫",
                    "active_or_key_ingredients": list(_TARGET_INGREDIENTS),
                    "usage": "學齡兒童一天1顆",
                    "net_content": "30粒",
                },
                "products": ["視易適葉黃素"],
                "brands": ["大研生醫"],
            },
            {
                "source": "embedded_image",
                "image_url": "https://x/embedded_a_fish_oil.jpg",
                "label_information": {
                    "product_name": "德國頂級魚油",
                    "brand_name": "大研生醫",
                    "active_or_key_ingredients": ["Fish Oil Concentrate"],
                },
                "products": ["德國頂級魚油"],
                "brands": ["大研生醫"],
            },
            {
                "source": "embedded_image",
                "image_url": "https://x/embedded_b_doctor_banner.jpg",
                "label_information": {"product_name": None, "brand_name": "大研生醫", "active_or_key_ingredients": []},
                "products": [],
                "brands": ["大研生醫"],
            },
        ],
    }
    combined["combined_claims"].extend(
        [
            {"source": "embedded_image", "image_url": "https://x/embedded_a_fish_oil.jpg", "claim": _claim("高濃度魚油")},
            {"source": "embedded_image", "image_url": "https://x/embedded_a_fish_oil.jpg", "claim": _claim("頂級魚油")},
            {"source": "embedded_image", "image_url": "https://x/embedded_b_doctor_banner.jpg", "claim": _claim("協助微胖", category="weight_loss")},
            {"source": "embedded_image", "image_url": "https://x/embedded_b_doctor_banner.jpg", "claim": _claim("幫你減重", category="weight_loss")},
            {"source": "embedded_image", "image_url": "https://x/embedded_b_doctor_banner.jpg", "claim": _claim("調整體質", category="medical_treatment_claim", flags=["medical_efficacy"])},
            {"source": "embedded_image", "image_url": "https://x/embedded_b_doctor_banner.jpg", "claim": _claim("醫師推薦", flags=["endorsement"])},
        ]
    )
    combined["combined_evidence_mentions"].append(
        {
            "source": "embedded_image",
            "image_url": "https://x/embedded_b_doctor_banner.jpg",
            "evidence": {"evidence_text": "王醫師代言推薦", "evidence_type": "expert_opinion", "possible_issue": "none"},
        }
    )
    return {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example-brand-site.test/product/lutein"},
        "combined_semantic_result": combined,
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "query": {"brand_name": "大研生醫", "product_name": "視易適葉黃素"},
            "attempted_sources": ["neo4j_product(connected_no_match)"],
        },
    }


# ---------------------------------------------------------------------------
# 測項 1-2：main webpage／同 target product embedded claim 保留
# ---------------------------------------------------------------------------


def test_main_webpage_target_claim_retained():
    report = generate_demo_report(_full_fixture())
    all_claims = " ".join((report.get("main_claims") or []) + (report.get("other_claims") or []))
    assert "水潤明亮190%" in all_claims


def test_same_target_embedded_claim_retained():
    combined = _full_fixture()
    combined["combined_semantic_result"]["combined_label_information"].append(
        {
            "source": "embedded_image",
            "image_url": "https://x/embedded_c_target_closeup.jpg",
            "label_information": {"product_name": "視易適葉黃素", "brand_name": "大研生醫", "active_or_key_ingredients": []},
            "products": ["視易適葉黃素"],
            "brands": ["大研生醫"],
        }
    )
    combined["combined_semantic_result"]["combined_claims"].append(
        {"source": "embedded_image", "image_url": "https://x/embedded_c_target_closeup.jpg", "claim": _claim("視易適葉黃素明星商品")}
    )
    report = generate_demo_report(combined)
    all_claims = " ".join((report.get("main_claims") or []) + (report.get("other_claims") or []))
    assert "視易適葉黃素明星商品" in all_claims
    # 確認這張新圖不會連帶把 embedded_b（doctor banner）本身的宣稱一併帶進來。
    assert "協助微胖" not in all_claims


# ---------------------------------------------------------------------------
# 測項 3-4：same brand other-product、multi-product carousel 排除
# ---------------------------------------------------------------------------


def test_same_brand_other_product_claim_excluded_from_target():
    report = generate_demo_report(_full_fixture())
    all_claims = " ".join((report.get("main_claims") or []) + (report.get("other_claims") or []))
    assert "高濃度魚油" not in all_claims
    assert "頂級魚油" not in all_claims


def test_multi_product_carousel_claims_excluded_from_target_risk():
    combined = _full_fixture()
    combined["combined_semantic_result"]["combined_label_information"][1]["products"] = [
        "德國頂級魚油",
        "德國專利苦瓜胜肽",
        "Lutein",
    ]
    report = generate_demo_report(combined)
    all_claims = " ".join((report.get("main_claims") or []) + (report.get("other_claims") or []))
    assert "高濃度魚油" not in all_claims


# ---------------------------------------------------------------------------
# 測項 5-9：其他產品／generic banner claims 進 page_context，不進 target risk
# ---------------------------------------------------------------------------


def test_other_product_claims_stored_page_context():
    semantic_source = _extract_semantic_source(_full_fixture())
    page_claims_text = " ".join(
        item.get("claim_text", "") for item in semantic_source.get("page_context_claims", [])
    )
    assert "高濃度魚油" in page_claims_text
    assert "協助微胖" in page_claims_text


def test_generic_brand_doctor_banner_excluded_from_target_risk():
    report = generate_demo_report(_full_fixture())
    all_claims = " ".join((report.get("main_claims") or []) + (report.get("other_claims") or []))
    assert "協助微胖" not in all_claims
    assert "幫你減重" not in all_claims


def test_doctor_banner_weight_loss_excluded():
    report = generate_demo_report(_full_fixture())
    assert "weight_loss" not in str(report)


def test_doctor_banner_body_constitution_excluded():
    report = generate_demo_report(_full_fixture())
    assert "調整體質" not in str(report)


def test_doctor_banner_medical_treatment_claim_excluded_from_target_reasons():
    report = generate_demo_report(_full_fixture())
    assert "醫療效能" not in (report.get("risk_reason") or "")
    assert "medical_treatment_claim" not in str(report.get("risk_reason") or "")


# ---------------------------------------------------------------------------
# 測項 10-12：expert endorsement／award／main webpage 自己的 target 宣稱
# ---------------------------------------------------------------------------


def test_brand_level_expert_endorsement_stored_page_context():
    semantic_source = _extract_semantic_source(_full_fixture())
    page_evidence_text = " ".join(
        item.get("evidence_text", "") for item in semantic_source.get("page_context_evidence_mentions", [])
    )
    assert "王醫師代言推薦" in page_evidence_text


def test_award_banner_stored_page_context():
    combined = _full_fixture()
    combined["combined_semantic_result"]["combined_evidence_mentions"].append(
        {
            "source": "embedded_image",
            "image_url": "https://x/embedded_b_doctor_banner.jpg",
            "evidence": {"evidence_text": "金石獎得獎產品", "evidence_type": "award", "possible_issue": "none"},
        }
    )
    semantic_source = _extract_semantic_source(combined)
    page_evidence_text = " ".join(
        item.get("evidence_text", "") for item in semantic_source.get("page_context_evidence_mentions", [])
    )
    assert "金石獎得獎產品" in page_evidence_text


def test_main_webpage_explicit_target_expert_endorsement_remains_target_claim():
    report = generate_demo_report(_full_fixture())
    all_endorsements = " ".join(report.get("endorsement_claims") or [])
    assert "眼科醫師推薦" in all_endorsements


# ---------------------------------------------------------------------------
# 測項 13-16：target claim_categories 與 page context 分離，reason 可追溯
# ---------------------------------------------------------------------------


def test_target_claim_categories_only_reflect_target_claims():
    report = generate_demo_report(_full_fixture())
    assert "weight_loss" not in str(report)


def test_page_context_categories_do_not_affect_target_risk():
    report = generate_demo_report(_full_fixture())
    all_claims = (report.get("main_claims") or []) + (report.get("other_claims") or [])
    for claim in all_claims:
        assert "協助微胖" not in claim
        assert "調整體質" not in claim


def test_target_risk_reason_traceable_to_target_claims():
    report = generate_demo_report(_full_fixture())
    all_target_claims = " ".join((report.get("main_claims") or []) + (report.get("other_claims") or []))
    if "醫療效能" in (report.get("risk_reason") or ""):
        assert "醫師推薦" in all_target_claims or "視易適葉黃素" in all_target_claims


def test_risk_level_not_hardcoded():
    combined = _full_fixture()
    combined["combined_semantic_result"]["combined_claims"] = [
        {"source": "link_text", "claim": _claim("成分說明")},
    ]
    report = generate_demo_report(combined)
    assert report["risk_level"] != "high"


# ---------------------------------------------------------------------------
# 測項 17-20：Pure URL Top 3、Detailed Analysis 分區、page context <=3、聲明
# ---------------------------------------------------------------------------


def test_pure_url_main_top3_only_target_claims():
    report = generate_demo_report(_full_fixture())
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "協助微胖" not in text
    assert "高濃度魚油" not in text


def test_detailed_analysis_separates_target_and_page_context():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    from report_agent import build_url_detailed_analysis_view

    view = build_url_detailed_analysis_view(context)
    flex = build_url_detailed_analysis_flex(view)
    text = _flex_text(flex)
    assert "目前產品宣稱" in text
    assert "頁面其他宣傳元素" in text
    assert "協助微胖" not in text


def test_page_context_display_capped_at_three():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    from report_agent import build_url_detailed_analysis_view

    view = build_url_detailed_analysis_view(context)
    assert len(view["page_context_items"]) <= 3


def test_page_context_has_disclaimer():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    from report_agent import build_url_detailed_analysis_view

    view = build_url_detailed_analysis_view(context)
    flex = build_url_detailed_analysis_flex(view)
    text = _flex_text(flex)
    assert "未確認是針對目前產品" in text


# ---------------------------------------------------------------------------
# 測項 21-23：evidence scope
# ---------------------------------------------------------------------------


def test_target_evidence_retained():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    target_texts = " ".join(item.get("evidence_text", "") for item in context["target_evidence_mentions"])
    assert "眼科醫師推薦" in target_texts


def test_other_product_evidence_separated():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    page_texts = " ".join(item.get("evidence_text", "") for item in context["page_context_evidence_mentions"])
    assert "王醫師代言推薦" in page_texts
    target_texts = " ".join(item.get("evidence_text", "") for item in context["target_evidence_mentions"])
    assert "王醫師代言推薦" not in target_texts


def test_generic_award_evidence_separated():
    combined = _full_fixture()
    combined["combined_semantic_result"]["combined_evidence_mentions"].append(
        {
            "source": "embedded_image",
            "image_url": "https://x/embedded_b_doctor_banner.jpg",
            "evidence": {"evidence_text": "金石獎得獎產品", "evidence_type": "award", "possible_issue": "none"},
        }
    )
    report = generate_demo_report(combined)
    analysis_id = main._create_url_claim_analysis_context(combined, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    page_texts = " ".join(item.get("evidence_text", "") for item in context["page_context_evidence_mentions"])
    assert "金石獎得獎產品" in page_texts


# ---------------------------------------------------------------------------
# 測項 24-26：final_summary_input／Analysis Context 保存 target／page context
# ---------------------------------------------------------------------------


def test_final_summary_input_stores_target_claims():
    report = generate_demo_report(_full_fixture())
    assert "水潤明亮190%" in (report.get("main_claims") or [])


def test_analysis_context_stores_target_claims():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    target_texts = " ".join(item.get("claim_text", "") for item in context["target_claims"])
    assert "水潤明亮190%" in target_texts
    assert "協助微胖" not in target_texts


def test_analysis_context_stores_page_context_claims():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    page_texts = " ".join(item.get("claim_text", "") for item in context["page_context_claims"])
    assert "協助微胖" in page_texts
    assert "高濃度魚油" in page_texts


# ---------------------------------------------------------------------------
# 測項 27-28：Ingredient filtering 不退步
# ---------------------------------------------------------------------------


def test_fish_oil_ingredient_contamination_still_excluded():
    report = generate_demo_report(_full_fixture())
    assert "Fish Oil Concentrate" not in report["active_ingredients"]
    assert set(_TARGET_INGREDIENTS).issubset(set(report["active_ingredients"]))


def test_bitter_melon_cinnamon_still_excluded():
    combined = _full_fixture()
    combined["combined_semantic_result"]["combined_label_information"][1]["label_information"][
        "active_or_key_ingredients"
    ] = ["Fish Oil Concentrate", "Bitter Melon", "Cinnamon"]
    report = generate_demo_report(combined)
    assert "Bitter Melon" not in report["active_ingredients"]
    assert "Cinnamon" not in report["active_ingredients"]


# ---------------------------------------------------------------------------
# 測項 29-36：既有功能無 regression
# ---------------------------------------------------------------------------


def test_url_product_data_not_regression():
    from report_agent import build_url_product_data_view
    from templates import build_url_product_data_flex

    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    view = build_url_product_data_view(context)
    flex = build_url_product_data_flex(view)
    text = _flex_text(flex)
    assert "視易適葉黃素" in text
    assert "Fish Oil Concentrate" not in text


def test_url_ingredient_risk_not_regression():
    pipeline_result = _full_fixture()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert has_sufficient_ingredient_data(context) is True
    view = build_ingredient_risk_view(context)
    assert "Fish Oil Concentrate" not in view["ingredients_to_watch"]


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
