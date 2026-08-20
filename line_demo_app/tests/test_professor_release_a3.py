"""Professor Release A3 — URL Semantic Context Final Closure 迴歸測試。

唯一 P1：URL semantic identity／ingredient evidence 沒有完整傳入
Risk Analysis／Analysis Context。

根因：research_pipeline/src/semantic_result_merger.py::
merge_link_text_and_image_semantics()（include_link_images=True 時才會
啟用）產生的 combined_semantic_result 是「多來源列表」形狀
（combined_label_information 是 [{source, label_information}, ...] 列表，
entities 欄位叫 combined_entities，claims／evidence_mentions 也各自多包一層
{source, claim}/{source, evidence}），跟一般扁平的
{label_information, entities, claims, evidence_mentions} 形狀完全不同。
report_agent.py 的 _extract_label_information()／_extract_entities()、以及
main.py 自己另外複製的一份 _extract_pipeline_identity_signals()，都只認得
扁平形狀，遇到多來源列表會直接讀到空值——即使 product_retrieval_bridge.py
的 extract_brand_and_product()（有自己另一份看得懂多來源列表的
_label_information_from_source()）已經正確查到品牌／產品名稱。

修法：_normalize_combined_semantic_source()（report_agent.py）在
_extract_semantic_source() 內把多來源列表壓平成單一扁平 dict，套用
conservative merge priority（main webpage 優先，webpage 沒有才用
embedded image 補充；不是 last-write-wins；成分類欄位全部來源 union +
dedupe），main.py 改呼叫同一份共用邏輯
（extract_label_information_and_entities()／
extract_claims_and_evidence_mentions()），不再自行複製一份。

不修改 Product Retrieval、不修改 Neo4j、不修改 Supabase、不修改語意萃取
prompt、不修改 HAS_EFFECT、不修改 Image flow、不修改 Interaction engine
（除了本輪指名的兩個 P2 文案微調）、不重構 Compact Flex、不做
Multi-image Bundle。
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
    generate_interaction_report,
    resolve_ingredient_evidence,
    has_sufficient_ingredient_data,
    build_ingredient_risk_view,
    build_url_product_data_view,
    build_url_detailed_analysis_view,
)
from templates import (
    build_risk_report_flex,
    build_interaction_flex,
    build_url_product_data_flex,
)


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
# 大研生醫 Ground Truth fixture：main webpage（完整身分／成分）＋
# embedded image（部分辨識，故意 product_name=None／ingredients=[] 以驗證
# 不會覆蓋掉 main webpage 已經有的值）。
# ---------------------------------------------------------------------------

_MAIN_WEBPAGE_LABEL_INFO = {
    "product_name": "視易適葉黃素",
    "brand_name": "大研生醫",
    "active_or_key_ingredients": [
        "FloraGLO游離型葉黃素",
        "ZeaONE游離型玉米黃素",
        "MaquiBright智利酒果",
        "BS7山桑子萃取",
        "AstaZine蝦紅素",
        "亞麻仁油",
        "維生素E",
    ],
    "usage": "學齡兒童一天1顆；青少年、上班族、長青族一天1至2顆",
    "net_content": "30粒",
    "warnings": ["孕婦或哺乳期婦女使用前請諮詢醫師"],
}


def _url_pipeline_result_with_embedded_image(product_status: str = "not_found") -> dict:
    return {
        "pipeline": {"input_type": "link"},
        "original_input": {"url": "https://example-brand-site.test/product/lutein"},
        "combined_semantic_result": {
            "combined_entities": {
                "products": ["視易適葉黃素"],
                "brands": ["大研生醫"],
                "ingredients": [],
            },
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
                {
                    "source": "link_text",
                    "claim": {
                        "claim_text": "效果高達18倍",
                        "claim_category": "health_benefit",
                        "certainty_level": "high",
                        "possible_red_flags": ["exaggeration"],
                    },
                },
            ],
            "combined_evidence_mentions": [
                {"source": "link_text", "evidence": {"mention": "眼科醫師推薦"}},
            ],
            "combined_label_information": [
                {"source": "link_text", "label_information": _MAIN_WEBPAGE_LABEL_INFO},
                {
                    "source": "embedded_image",
                    "image_url": "https://example-brand-site.test/img1.jpg",
                    "label_information": {
                        "product_name": None,
                        "brand_name": None,
                        "active_or_key_ingredients": [],
                    },
                },
            ],
        },
        "product_retrieval_stage": {
            "status": product_status,
            "source": None,
            "product": None,
            "query": {"brand_name": "大研生醫", "product_name": "視易適葉黃素"},
            "attempted_sources": ["neo4j_product(connected_no_match)"],
        },
    }


# ---------------------------------------------------------------------------
# 測項 1-5：main webpage 不被 embedded image 的 None／空值覆蓋、union、dedupe
# ---------------------------------------------------------------------------


def test_main_webpage_product_identity_not_overwritten_by_embedded_image_none():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image())
    assert report["product_name"] == "視易適葉黃素"


def test_main_webpage_brand_not_overwritten_by_embedded_image_none():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image())
    assert report["brand_name"] == "大研生醫"


def test_main_webpage_ingredients_not_cleared_by_embedded_image_empty_list():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image())
    assert "FloraGLO游離型葉黃素" in report["active_ingredients"]
    assert len(report["active_ingredients"]) >= 7


def test_main_and_embedded_ingredients_union_when_embedded_image_eligible():
    """A3.1 更新：main webpage 與 embedded image 的成分 union 不再無條件
    發生，只有 embedded image 通過 Task 4 eligibility（這裡用 CASE C：沒有
    product identity，但品牌與 target 一致，且成分與 main webpage primary
    ingredients 有 overlap）才會合併，見
    test_embedded_image_no_identity_no_overlap_does_not_merge() 反例。
    """
    pipeline_result = _url_pipeline_result_with_embedded_image()
    embedded_entry = pipeline_result["combined_semantic_result"]["combined_label_information"][1]
    embedded_entry["brands"] = ["大研生醫"]
    embedded_entry["label_information"]["active_or_key_ingredients"] = ["FloraGLO游離型葉黃素", "輔酶Q10"]
    report = generate_demo_report(pipeline_result)
    assert "輔酶Q10" in report["active_ingredients"]
    assert "FloraGLO游離型葉黃素" in report["active_ingredients"]


def test_embedded_image_no_identity_no_overlap_does_not_merge():
    """A3.1 Task 4 CASE C 反例：embedded image 沒有 product identity、也沒有
    品牌資訊、成分跟 main webpage 完全沒有 overlap，不得自動合併。"""
    pipeline_result = _url_pipeline_result_with_embedded_image()
    pipeline_result["combined_semantic_result"]["combined_label_information"][1]["label_information"][
        "active_or_key_ingredients"
    ] = ["輔酶Q10"]
    report = generate_demo_report(pipeline_result)
    assert "輔酶Q10" not in report["active_ingredients"]
    assert "FloraGLO游離型葉黃素" in report["active_ingredients"]


def test_ingredients_deduped_across_sources():
    pipeline_result = _url_pipeline_result_with_embedded_image()
    pipeline_result["combined_semantic_result"]["combined_label_information"][1]["label_information"][
        "active_or_key_ingredients"
    ] = ["FloraGLO游離型葉黃素", "FloraGLO游離型葉黃素"]
    report = generate_demo_report(pipeline_result)
    assert report["active_ingredients"].count("FloraGLO游離型葉黃素") == 1


# ---------------------------------------------------------------------------
# 測項 6-10：URL DB not_found 時 semantic identity／ingredients 保留，
# final_summary_input product_identified=True，identity_source != official
# ---------------------------------------------------------------------------


def test_url_db_not_found_retains_semantic_product_identity():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image(product_status="not_found"))
    assert report["product_name"] == "視易適葉黃素"


def test_url_db_not_found_retains_semantic_brand():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image(product_status="not_found"))
    assert report["brand_name"] == "大研生醫"


def test_url_db_not_found_retains_semantic_ingredients():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image(product_status="not_found"))
    assert len(report["active_ingredients"]) >= 7


def test_final_summary_input_product_identified_true_for_real_url_case():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image(product_status="not_found"))
    assert report["product_identified"] is True


def test_identity_source_not_equal_to_official_verified_when_db_not_found():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image(product_status="not_found"))
    assert report["identity_source"] == "webpage_semantic"
    assert report["identity_source"] != "official_verified"


def test_identity_source_is_official_verified_when_db_found():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image(product_status="found"))
    assert report["identity_source"] == "official_verified"


# ---------------------------------------------------------------------------
# 測項 11-13：URL Analysis Context 保存 product／brand／ingredients
# ---------------------------------------------------------------------------


def test_url_analysis_context_stores_product():
    pipeline_result = _url_pipeline_result_with_embedded_image()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert context["product_name"] == "視易適葉黃素"
    assert context["semantic_product_name"] == "視易適葉黃素"


def test_url_analysis_context_stores_brand():
    pipeline_result = _url_pipeline_result_with_embedded_image()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert context["brand_name"] == "大研生醫"
    assert context["semantic_brand_name"] == "大研生醫"


def test_url_analysis_context_stores_ingredients():
    pipeline_result = _url_pipeline_result_with_embedded_image()
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    assert "FloraGLO游離型葉黃素" in context["semantic_ingredients"]
    assert len(context["semantic_ingredients"]) >= 7


# ---------------------------------------------------------------------------
# 測項 14-18：「查看產品資料」顯示 semantic product/brand/ingredients，
# 明確標示網頁辨識 != 官方紀錄，不把品牌官網當 TFDA evidence
# ---------------------------------------------------------------------------


def test_view_product_data_displays_semantic_product():
    pipeline_result = _url_pipeline_result_with_embedded_image(product_status="not_found")
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_product_data", analysis_id, "line_user_1", "token")
    finally:
        restore()
    assert len(sent) == 1
    kind, alt, flex = sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "視易適葉黃素" in text


def test_view_product_data_displays_semantic_brand():
    pipeline_result = _url_pipeline_result_with_embedded_image(product_status="not_found")
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_product_data", analysis_id, "line_user_1", "token")
    finally:
        restore()
    text = _flex_text(sent[0][2])
    assert "大研生醫" in text


def test_view_product_data_displays_semantic_ingredients_not_insufficient_message():
    pipeline_result = _url_pipeline_result_with_embedded_image(product_status="not_found")
    report = generate_demo_report(pipeline_result)
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    sent, restore = _reply_capture()
    try:
        main._handle_analysis_extension_postback("view_product_data", analysis_id, "line_user_1", "token")
    finally:
        restore()
    text = _flex_text(sent[0][2])
    assert "FloraGLO游離型葉黃素" in text
    assert "本次未能辨識出明確的主要成分" not in text
    assert "本次未取得可辨識的成分資料" not in text


def test_view_product_data_states_webpage_recognition_not_official_record():
    view = build_url_product_data_view(
        {"product_name": "視易適葉黃素", "brand_name": "大研生醫", "semantic_ingredients": ["葉黃素"], "official_record_found": False}
    )
    flex = build_url_product_data_flex(view)
    text = _flex_text(flex)
    assert "以上為網頁內容辨識結果，不代表官方產品登記資料。" in text
    assert "目前未取得相符的官方產品紀錄。" in text


def test_brand_website_not_shown_as_tfda_evidence():
    view = build_url_product_data_view(
        {"product_name": "視易適葉黃素", "brand_name": "大研生醫", "semantic_ingredients": ["葉黃素"], "official_record_found": False}
    )
    flex = build_url_product_data_flex(view)
    text = _flex_text(flex)
    assert "TFDA" not in text
    assert "官方核准" not in text
    assert "衛福部核可" not in text


# ---------------------------------------------------------------------------
# 測項 19-20：URL 主卡字數預算、詳細分析上限維持不變
# ---------------------------------------------------------------------------


def test_url_primary_card_text_budget_unchanged():
    report = generate_demo_report(_url_pipeline_result_with_embedded_image())
    flex = build_risk_report_flex(report)
    text = _flex_text(flex)
    assert "AI 分析摘要" not in text
    assert len(text) <= 700


def test_url_detailed_bounds_unchanged():
    pipeline_result = _url_pipeline_result_with_embedded_image()
    report = generate_demo_report(pipeline_result)
    report["main_claims"] = [f"宣稱{i}" for i in range(10)]
    report["other_claims"] = [f"其他宣稱{i}" for i in range(10)]
    report["endorsement_claims"] = [f"佐證{i}" for i in range(10)]
    report["risk_signals"] = [f"風險{i}" for i in range(10)]
    analysis_id = main._create_url_claim_analysis_context(pipeline_result, report, "line_user_1")
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    view = build_url_detailed_analysis_view(context)
    assert len(view["claims"]) <= 5
    assert len(view["evidence"]) <= 3
    assert len(view["other_risks"]) <= 3


# ---------------------------------------------------------------------------
# 測項 21-22：Interaction P2 文案
# ---------------------------------------------------------------------------


def _interaction_pipeline_result() -> dict:
    item = {
        "subject": "魚油",
        "object": "紅麴",
        "reason_mechanism": "也具有抗凝血效果",
        "symptoms": "可能增加出血風險",
        "severity": "high",
    }
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "combined_semantic_result": {"entities": {"ingredients": ["魚油", "紅麴"]}, "label_information": {}, "claims": []},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "success",
            "result": {"query": {"subjects": ["魚油"], "objects": ["紅麴"]}, "assessed_interactions": [item]},
            "error": None,
        },
    }


def test_interaction_no_duplicated_keneng_wording():
    report = generate_interaction_report(_interaction_pipeline_result())
    flex = build_interaction_flex(report)
    text = _flex_text(flex)
    assert "可能需要留意：可能" not in text
    assert "需要留意：可能增加出血風險" in text


def test_interaction_source_no_longer_says_drug_interaction_database():
    analysis_id = main._create_interaction_analysis_context(
        generate_interaction_report(_interaction_pipeline_result()), "line_user_1"
    )
    context = analysis_context.get_analysis_context(analysis_id, "line_user_1")
    source_text = "\n".join(context["source_summary"])
    assert "藥物交互作用資料庫" not in source_text
    assert "系統整理的交互作用資料" in source_text
    assert "僅供參考" in source_text


# ---------------------------------------------------------------------------
# 測項 23-28：既有功能無 regression
# ---------------------------------------------------------------------------


def test_image_ingredient_risk_not_regression():
    """對應 A2 已 PASS 的『Image Product DB not_found 仍可使用 OCR
    ingredients 做成分風險』，本輪未修改 Image flow，須維持 PASS。"""
    context = {
        "product_name": "金盞花葉黃素凍",
        "verified_ingredients": [],
        "ingredient_evidence": ["葉黃素", "玉米黃素"],
        "ingredient_evidence_source": "semantic_recognition",
    }
    assert has_sufficient_ingredient_data(context) is True
    view = build_ingredient_risk_view(context)
    assert "葉黃素" in view["ingredients_to_watch"]


def test_ucc_ordinary_food_not_regression():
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


def test_voice_candidate_recovery_not_regression():
    non_speech_result = {"pipeline": {"input_type": "text"}, "product_retrieval_stage": {"status": "not_found"}}
    assert main._maybe_build_speech_candidate_message("u1", non_speech_result, "registration_query") is None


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
    assert "降低低密度膽固醇" in report["effects"]


def test_profile_not_regression():
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油會有什麼副作用嗎？"},
        "knowledge_retrieval_stage": {"enabled": True, "status": "disabled", "result": {}, "error": None},
        "user_profile_context": None,
    }
    report = generate_demo_report(pipeline_result)
    assert "profile_alert_section" in report
