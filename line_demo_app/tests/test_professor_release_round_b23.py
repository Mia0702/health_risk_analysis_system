"""Professor Release Round B.2.3 — Hard Conflict Safety Guard、
Source-Coupled Product Identity、Merged Product Summary Final Closure。

真實 LINE 案例（Section 1）：使用者傳了兩張完全不同產品的照片
（配方時代 85%高濃度頂級魚油 vs 維滿商品 SINSTON-GPH Cap 山楂萃取物），
系統正確判斷 identity conflict，但使用者回「一樣」後，舊版
force_same_product 邏輯會直接無條件合併——變成用配方時代的品牌查詢
SINSTON 的產品，並實際執行 Product Retrieval／Interaction Retrieval／
Risk Analysis，把兩個不相關產品的成分混成一份分析結果。這是 P0。

本輪把 identity_conflicts 的布林判斷升級成三段式
identity_conflict_level ∈ {none, soft, hard}（multimodal_merge.py），
只有 soft conflict 才允許使用者確認合併；hard conflict 不管使用者輸入
什麼（含誤按「是，同一產品」），一律拒絕合併、不執行任何
Retrieval／Risk Analysis，只顯示衝突解決 UI。

不修改 interaction_checker.py、Neo4j/Supabase、Flex scaling 機制、
URL flow、Profile、Pending Bundle 架構本身、semantic extraction prompt。
Same-product resolution 全部留在 deterministic merge／clarification
layer，不靠 Prompt 猜測。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
from report_agent import generate_product_query_report
from templates import build_product_query_flex


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()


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


def _push_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda user_id, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _reply_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _capture_all(monkeypatch):
    return _reply_capture(monkeypatch), _push_capture(monkeypatch)


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _fake_product_retrieval_not_found(brand_name=None, product_name=None):
    return {
        "status": "not_found",
        "source": None,
        "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product", "neo4j_supplement_product"],
    }


def _fake_knowledge_retrieval_disabled(semantic_input, save_outputs=False):
    return {"knowledge_status": "disabled", "interaction_results": [], "query": {"subjects": [], "objects": []}}


def _patch_retrieval(monkeypatch, product_fn=None, knowledge_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", knowledge_fn or _fake_knowledge_retrieval_disabled)


def _image_pipeline_result(*, brand=None, product=None, raw_text="", active_or_key_ingredients=None):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": raw_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product,
                "brand_name": brand,
                "active_or_key_ingredients": active_or_key_ingredients or [],
            },
            "entities": {"ingredients": active_or_key_ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _merge_two(brand_a, product_a, brand_b, product_b, ing_a=None, ing_b=None, force_same_product=False,
               identifiers_a=None, identifiers_b=None, manufacturer_a=None, manufacturer_b=None):
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={
            "brand_name": brand_a, "product_name": product_a,
            "active_or_key_ingredients": ing_a or [], "manufacturer": manufacturer_a,
        },
        entities={}, raw_analysis_text="", package_identifiers=identifiers_a or [],
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={
            "brand_name": brand_b, "product_name": product_b,
            "active_or_key_ingredients": ing_b or [], "manufacturer": manufacturer_b,
        },
        entities={}, raw_analysis_text="", package_identifiers=identifiers_b or [],
    )
    return multimodal_merge.merge_bundle_items(bundle, force_same_product=force_same_product)


def _make_hard_conflict_bundle(monkeypatch):
    """真實 P0 案例：配方時代 85%高濃度頂級魚油 vs 維滿商品 SINSTON-GPH
    Cap，跑到「開始分析」後產生 hard conflict 卡片＋pending clarification。
    """
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="配方時代", product="85%高濃度頂級魚油", active_or_key_ingredients=["Omega-3", "魚油"]
        ),
    )
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="維滿商品", product="SINSTON-GPH Cap（芯靈靈-GPH膠囊）",
            active_or_key_ingredients=["山楂萃取物", "橄欖葉精華液", "山楂精油液"],
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    from test_professor_release_round_b1 import _fake_question_semantic_extraction  # noqa

    _fake_question_semantic_extraction(monkeypatch, {})
    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "start_token", _FakeBackgroundTasks()
    )
    return bundle, reply_sent, push_sent


# ---------------------------------------------------------------------------
# Tests — Conflict Level（Section 24，測項 1-10）
# ---------------------------------------------------------------------------


def test_formula_era_naming_variations_none():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油（高濃度魚油）",
        "配方時代", "配方時代 85% 高濃度頂級魚油",
    )
    assert merged["identity_conflict_level"] == "none"


def test_same_brand_minor_name_variation_none_or_soft():
    merged = _merge_two("海力", "頂級魚油", "海力", "深海魚油", ing_a=["Omega-3"], ing_b=["Omega-3"])
    assert merged["identity_conflict_level"] in ("none", "soft")


def test_same_product_parenthetical_variation_none():
    merged = _merge_two("同品牌", "頂級魚油（濃縮魚油）", "同品牌", "頂級魚油")
    assert merged["identity_conflict_level"] == "none"


def test_different_primary_brands_and_products_hard():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油",
        "維滿商品", "SINSTON-GPH Cap",
        ing_a=["Omega-3", "魚油"], ing_b=["山楂萃取物", "橄欖葉精華液"],
    )
    assert merged["identity_conflict_level"] == "hard"


def test_formula_era_fish_oil_vs_sinston_hard():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油",
        "維滿商品", "SINSTON-GPH Cap（芯靈靈-GPH膠囊）",
        ing_a=["Omega-3", "魚油"],
        ing_b=["山楂萃取物", "橄欖葉精華液", "山楂精油液"],
    )
    assert merged["identity_conflict_level"] == "hard"
    assert merged["identity_conflicts"] != []


def test_fish_oil_vs_ucc_hard():
    merged = _merge_two("大研生醫", "魚油", "UCC", "UCC咖啡", ing_a=["Omega-3"], ing_b=["咖啡因"])
    assert merged["identity_conflict_level"] == "hard"


def test_same_generic_ingredient_alone_does_not_make_same_product():
    merged = _merge_two(
        "同品牌", "特級魚油膠囊", "同品牌", "深海魚油精華",
        ing_a=["魚油"], ing_b=["魚油"],
    )
    assert merged["identity_conflict_level"] != "none"
    assert merged["merged_product_identity"] is None


def test_manufacturer_difference_alone_does_not_create_hard_conflict():
    merged = _merge_two(
        "海力", "頂級魚油", "海力", "深海魚油",
        ing_a=["Omega-3"], ing_b=["Omega-3"],
        manufacturer_a="廠商A", manufacturer_b="廠商B",
    )
    assert merged["identity_conflict_level"] != "hard"


def test_different_official_identifiers_hard():
    merged = _merge_two(
        "同品牌", "頂級魚油", "同品牌", "頂級魚油",
        identifiers_a=[{
            "raw_value": "衛部健食字第A00111號", "normalized_value": "A00111",
            "identifier_type": "health_food_permit_candidate", "source_index": 0,
            "verification_status": "observed_on_package",
        }],
        identifiers_b=[{
            "raw_value": "衛部健食字第B00222號", "normalized_value": "B00222",
            "identifier_type": "health_food_permit_candidate", "source_index": 1,
            "verification_status": "observed_on_package",
        }],
    )
    assert merged["identity_conflict_level"] == "hard"


def test_source_items_preserved_regardless_of_conflict_level():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油", "維滿商品", "SINSTON-GPH Cap",
        ing_a=["Omega-3"], ing_b=["山楂萃取物"],
    )
    assert merged["identity_conflict_level"] == "hard"
    assert len(merged["source_items"]) == 2
    assert merged["source_items"][0]["label_information"]["product_name"] == "85%高濃度頂級魚油"
    assert merged["source_items"][1]["label_information"]["product_name"] == "SINSTON-GPH Cap"


# ---------------------------------------------------------------------------
# Tests — User Confirmation（Section 25，測項 11-20）
# ---------------------------------------------------------------------------


def test_soft_conflict_confirm_merge_allowed():
    merged = _merge_two(
        "海力", "頂級魚油", "海力", "深海魚油",
        ing_a=["Omega-3"], ing_b=["Omega-3"], force_same_product=True,
    )
    assert merged["identity_conflict_level"] == "none"
    assert merged["identity_conflicts"] == []
    assert merged["merged_product_identity"] is not None


def test_hard_conflict_confirm_button_unavailable(monkeypatch):
    _make_hard_conflict_bundle(monkeypatch)
    _, push_sent = None, None
    bundle, reply_sent, push_sent = _make_hard_conflict_bundle(monkeypatch)
    kind, alt, flex = push_sent[0]
    text = _flex_text(flex)
    assert "是，同一產品" not in text
    assert "confirm_same_multimodal_product" not in text


def test_hard_conflict_text_yiyang_no_merge(monkeypatch):
    _make_hard_conflict_bundle(monkeypatch)
    calls = []
    monkeypatch.setattr(
        main, "_finalize_multimodal_bundle_and_push",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    reply_sent = _reply_capture(monkeypatch)
    pending = main._get_active_clarification("u1")
    main._handle_multimodal_clarification_postback(
        "confirm_same_multimodal_product", pending["clarification_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert calls == []
    assert reply_sent == [("text", main.HARD_CONFLICT_CONFIRM_DECLINE_TEXT)]


def test_hard_conflict_text_shi_no_merge(monkeypatch):
    _make_hard_conflict_bundle(monkeypatch)
    assert main._classify_clarification_reply("是") == "confirm"
    reply_sent = _reply_capture(monkeypatch)
    pending = main._get_active_clarification("u1")
    main._handle_multimodal_clarification_postback(
        "confirm_same_multimodal_product", pending["clarification_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert reply_sent == [("text", main.HARD_CONFLICT_CONFIRM_DECLINE_TEXT)]


def test_hard_conflict_never_calls_product_retrieval(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "run_product_retrieval", lambda **kwargs: calls.append(kwargs) or _fake_product_retrieval_not_found(**kwargs))
    monkeypatch.setattr(main, "run_knowledge_retrieval", _fake_knowledge_retrieval_disabled)
    _make_hard_conflict_bundle(monkeypatch)
    assert calls == []


def test_hard_conflict_never_calls_knowledge_retrieval(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "run_product_retrieval", _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", lambda **kwargs: calls.append(kwargs) or _fake_knowledge_retrieval_disabled(**kwargs))
    _make_hard_conflict_bundle(monkeypatch)
    assert calls == []


def test_hard_conflict_never_calls_risk_pipeline_report(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_push_pipeline_report_with_intent", lambda *a, **k: calls.append((a, k)))
    _make_hard_conflict_bundle(monkeypatch)
    assert calls == []


def test_hard_conflict_ingredients_not_unioned():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油", "維滿商品", "SINSTON-GPH Cap",
        ing_a=["Omega-3", "魚油"], ing_b=["山楂萃取物", "橄欖葉精華液"],
    )
    assert merged["identity_conflict_level"] == "hard"
    assert merged["ingredients"] == []
    assert merged["active_or_key_ingredients"] == []


def test_hard_conflict_claims_not_unioned():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image",
        semantic_result={"claims": [{"claim_text": "顧眼睛", "claim_category": "health_benefit"}]},
        label_information={"brand_name": "配方時代", "product_name": "85%高濃度頂級魚油"},
        entities={}, raw_analysis_text="",
    )
    pmb.append_image_item(
        bundle, input_type="image",
        semantic_result={"claims": [{"claim_text": "促進消化", "claim_category": "health_benefit"}]},
        label_information={"brand_name": "維滿商品", "product_name": "SINSTON-GPH Cap"},
        entities={}, raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["identity_conflict_level"] == "hard"
    assert merged["claims"] == []


def test_pending_state_cleared_safely_on_cancel(monkeypatch):
    bundle, reply_sent, push_sent = _make_hard_conflict_bundle(monkeypatch)
    reply_sent2 = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "cancel_multimodal_bundle", bundle["bundle_id"], "u1", "cancel_token", _FakeBackgroundTasks()
    )
    assert reply_sent2 == [("text", main.MULTIMODAL_BUNDLE_CANCELLED_MESSAGE)]
    # 即使 bundle 已經被取消，稍後才送達的「一樣」文字回覆仍要安全地被拒絕
    # 合併，不能整個 500——這是安全邊界，不是使用者體驗細節。
    pending = main._get_active_clarification("u1")
    assert pending is not None
    reply_sent3 = _reply_capture(monkeypatch)
    main._handle_multimodal_clarification_postback(
        "confirm_same_multimodal_product", pending["clarification_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert reply_sent3 == [("text", main.HARD_CONFLICT_CONFIRM_DECLINE_TEXT)]


# ---------------------------------------------------------------------------
# Tests — Identity Provenance（Section 26，測項 21-26）
# ---------------------------------------------------------------------------


def test_brand_product_same_source_accepted():
    merged = _merge_two("配方時代", "85%高濃度頂級魚油", "配方時代", "85%高濃度頂級魚油")
    assert merged["identity_conflict_level"] == "none"
    assert merged["merged_identity"]["product_source_indices"] == [0, 1]
    assert merged["merged_identity"]["brand_source_indices"] == [0, 1]


def test_compatible_sources_accepted():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油（高濃度魚油）",
        "配方時代", "配方時代85%高濃度頂級魚油",
    )
    assert merged["identity_conflict_level"] == "none"
    assert merged["merged_identity"]["product_source_indices"] == [0, 1]


def test_unrelated_cross_source_brand_product_rejected():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油", "維滿商品", "SINSTON-GPH Cap",
        ing_a=["Omega-3"], ing_b=["山楂萃取物"],
    )
    assert merged["identity_conflict_level"] == "hard"
    assert merged["merged_identity"]["product_source_indices"] == []
    assert merged["merged_identity"]["brand_source_indices"] == []
    assert merged["merged_identity"]["product_name"] is None
    assert merged["merged_identity"]["brand_name"] is None


def test_never_query_formula_era_brand_with_sinston_product(monkeypatch):
    calls = []
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda **kwargs: calls.append(kwargs) or _fake_product_retrieval_not_found(**kwargs),
    )
    monkeypatch.setattr(main, "run_knowledge_retrieval", _fake_knowledge_retrieval_disabled)
    _make_hard_conflict_bundle(monkeypatch)
    for call in calls:
        assert not (call.get("brand_name") == "配方時代" and call.get("product_name") == "SINSTON-GPH Cap")
    assert calls == []


def test_merged_identity_source_indices_preserved_on_soft_confirm():
    merged = _merge_two(
        "海力", "頂級魚油", "海力", "深海魚油",
        ing_a=["Omega-3"], ing_b=["Omega-3"], force_same_product=True,
    )
    assert merged["merged_identity"]["product_source_indices"] == [0, 1]
    assert merged["merged_identity"]["conflict_level"] == "none"


def test_user_confirmed_flag_does_not_clear_hard_conflict():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油", "維滿商品", "SINSTON-GPH Cap",
        ing_a=["Omega-3"], ing_b=["山楂萃取物"], force_same_product=True,
    )
    assert merged["identity_conflict_level"] == "hard"
    assert merged["identity_conflicts"] != []
    assert merged["merged_identity"]["user_confirmed_same_product"] is True
    assert merged["merged_identity"]["product_name"] is None


# ---------------------------------------------------------------------------
# Tests — Product Card（Section 27，測項 27-32）
# ---------------------------------------------------------------------------


def _fake_pipeline_result(product_name, brand_name, ingredients):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": None},
        "tool_stage": {"tool_name": "multimodal_bundle", "tool_result": {}, "analysis_text": ""},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product_name,
                "brand_name": brand_name,
                "active_or_key_ingredients": ingredients,
            },
            "entities": {"ingredients": ingredients, "products": [], "brands": []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def test_product_name_shown_when_available():
    report = generate_product_query_report(
        _fake_pipeline_result("85%高濃度頂級魚油", "配方時代", ["Omega-3"])
    )
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "產品：85%高濃度頂級魚油" in text


def test_brand_still_shown():
    report = generate_product_query_report(
        _fake_pipeline_result("85%高濃度頂級魚油", "配方時代", ["Omega-3"])
    )
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "品牌：配方時代" in text


def test_merged_analysis_ingredients_used_in_report(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", active_or_key_ingredients=["Omega-3"])
    )
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="配方時代", product="配方時代85%高濃度頂級魚油",
            active_or_key_ingredients=["挪威高濃度魚油", "TG魚油"],
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    merged = multimodal_merge.merge_bundle_items(bundle)
    pipeline_result = main._build_pipeline_result_from_merged_stage(merged)
    report = generate_product_query_report(pipeline_result)
    assert set(report["top_ingredients"]) == {"Omega-3", "挪威高濃度魚油", "TG魚油"}


def test_report_top_ingredients_max_three():
    ingredients = ["成分A", "成分B", "成分C", "成分D", "成分E"]
    report = generate_product_query_report(
        _fake_pipeline_result("測試產品", "測試品牌", ingredients)
    )
    assert len(report["top_ingredients"]) <= 3


def test_full_label_ingredients_unaffected_by_top_three_cap():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={
            "brand_name": "配方時代", "product_name": "85%高濃度頂級魚油",
            "ingredients": ["魚油", "維生素E", "明膠", "甘油", "水"],
            "active_or_key_ingredients": ["魚油"],
        },
        entities={}, raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert len(merged["ingredients"]) == 5


def test_product_not_found_wording_unchanged():
    report = generate_product_query_report(_fake_pipeline_result(None, None, []))
    assert report["product_identified"] is False
    assert report["no_product_message"] == "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。"
    flex = build_product_query_flex(report)
    text = _flex_text(flex)
    assert "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。" in text
