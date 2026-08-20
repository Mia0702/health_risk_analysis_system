"""Professor Release P1 Reliability Patch 迴歸測試。

背景（Golden Evaluation Framework 發現的兩個 P1）：

P1-A：effect_query 的 semantic entity 類別非決定性。同一句「魚油有什麼
作用？」，GPT 有時把「魚油」歸進 entities.ingredients，有時歸進
entities.products，intent 兩次都正確判成 effect_query，但舊版
_extract_query_ingredient_for_effect()（main.py／report_agent.py 各自
一份）只讀 entities.ingredients，第二種情況會讓 HAS_EFFECT 查詢被跳過。
修法：新增 Priority 2 fallback 到 entities.products 第一個合理值，取到
的候選字串仍然只會拿去對 Neo4j Ingredient 做 HAS_EFFECT 查詢，不會把
Product 名稱直接當成 Ingredient 的功效來源。

P1-B：brand/company-only Product Verification 查詢缺口（Evaluation FAIL：
PROD-007，「維達股份有限公司有健康食品許可的產品嗎？」）。根因：
product_retrieval_bridge.extract_brand_and_product() 只讀
label_information.brand_name 與 entities.products，完全沒有讀取
entities.brands／entities.organizations。修法：新增
main.py::_attach_brand_only_product_candidate_lookup()，只在既有兩段
查詢都沒有結果、且能解析出唯一的品牌／申請商候選時，才重用既有的
run_product_retrieval(brand_name=X, product_name=None)，多筆候選時沿用
既有 registration_fallback_stage／match_kind="ambiguous" 機制，不自行
擇一。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import generate_effect_report
from report_agent import _extract_query_ingredient_for_effect as report_agent_extract_ingredient


def _semantic_pipeline_result(ingredients=None, products=None, brand_name=None, product_name=None, text=""):
    return {
        "original_input": {"text": text},
        "combined_semantic_result": {
            "entities": {"ingredients": ingredients or [], "products": products or []},
            "label_information": {"brand_name": brand_name, "product_name": product_name},
            "claims": [],
        },
    }


# ---------------------------------------------------------------------------
# P1-A 測項 1-3：main.py::_extract_query_ingredient_for_effect() priority
# ---------------------------------------------------------------------------


def test_ingredients_present_products_empty_uses_ingredients():
    pipeline_result = _semantic_pipeline_result(ingredients=["魚油"], products=[])
    assert main._extract_query_ingredient_for_effect(pipeline_result) == "魚油"


def test_ingredients_empty_products_present_falls_back_to_products():
    pipeline_result = _semantic_pipeline_result(ingredients=[], products=["魚油"])
    assert main._extract_query_ingredient_for_effect(pipeline_result) == "魚油"


def test_both_present_ingredients_take_priority_over_products():
    pipeline_result = _semantic_pipeline_result(ingredients=["DHA"], products=["魚油"])
    assert main._extract_query_ingredient_for_effect(pipeline_result) == "DHA"


# ---------------------------------------------------------------------------
# P1-A 測項 2（延伸）：products fallback 取到的候選仍必須經過 Neo4j
# Ingredient 比對，不得直接當成已找到功效。
# ---------------------------------------------------------------------------


def test_products_fallback_candidate_still_goes_through_effect_retrieval(monkeypatch):
    captured = {}

    def fake_run_ingredient_effect_retrieval(ingredient_name):
        captured["ingredient_name"] = ingredient_name
        return {
            "status": "found",
            "query_ingredient": ingredient_name,
            "matched_ingredient_name": "魚油(EPA/DHA)",
            "effects": [{"name": "抑制發炎反應"}],
            "effect_count": 1,
            "source": "neo4j_ingredient_effect",
        }

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", fake_run_ingredient_effect_retrieval)

    pipeline_result = _semantic_pipeline_result(ingredients=[], products=["魚油"])
    main._attach_ingredient_effect_retrieval(pipeline_result)

    assert captured["ingredient_name"] == "魚油"
    assert pipeline_result["ingredient_effect_retrieval_stage"]["status"] == "found"


# ---------------------------------------------------------------------------
# P1-A 測項 4：products fallback 候選其實是「產品名稱」（不是成分）時，
# 不得偽造出功效——Neo4j Ingredient 比對三步驟都不會命中，必須誠實
# not_found，不得改去讀 Product CLAIMS_EFFECT。
# ---------------------------------------------------------------------------


def test_product_name_as_products_fallback_candidate_does_not_fabricate_effect(monkeypatch):
    def fake_run_ingredient_effect_retrieval(ingredient_name):
        # 模擬真實 Neo4j 行為：「威望身寶寧」是產品名稱，不是 Ingredient
        # 節點，find_ingredient_effects() 三種比對都不會命中。
        return {
            "status": "not_found",
            "query_ingredient": ingredient_name,
            "matched_ingredient_name": None,
            "effects": [],
            "effect_count": 0,
            "source": "neo4j_ingredient_effect",
        }

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", fake_run_ingredient_effect_retrieval)

    pipeline_result = _semantic_pipeline_result(ingredients=[], products=["威望身寶寧"])
    main._attach_ingredient_effect_retrieval(pipeline_result)

    stage = pipeline_result["ingredient_effect_retrieval_stage"]
    assert stage["status"] == "not_found"
    assert stage["effects"] == []

    report = generate_effect_report(pipeline_result)
    assert report["effect_status"] == "not_found"
    assert report["effects"] == []
    assert "尚未收錄足夠" in report["conclusion_text"]


# ---------------------------------------------------------------------------
# P1-A 測項 5：main.py／report_agent.py 兩份 helper 必須有相同 priority。
# ---------------------------------------------------------------------------


def test_main_and_report_agent_ingredient_extraction_priority_are_consistent():
    cases = [
        {"ingredients": ["魚油"], "products": []},
        {"ingredients": [], "products": ["魚油"]},
        {"ingredients": ["DHA"], "products": ["魚油"]},
        {"ingredients": [], "products": []},
    ]
    for case in cases:
        pipeline_result = _semantic_pipeline_result(**case)
        assert main._extract_query_ingredient_for_effect(pipeline_result) == report_agent_extract_ingredient(
            pipeline_result
        )


# ---------------------------------------------------------------------------
# P1-B 測項 6：label_information.brand_name 仍為最高優先，即使 entities
# 也有 brands／organizations，一律不覆蓋既有解析結果。
# ---------------------------------------------------------------------------


def test_label_brand_name_present_blocks_brand_only_fallback():
    pipeline_result = _semantic_pipeline_result(brand_name="威望", products=[])
    pipeline_result["combined_semantic_result"]["entities"]["brands"] = ["維達股份有限公司"]
    assert main._extract_brand_only_applicant_candidate(pipeline_result) is None


# ---------------------------------------------------------------------------
# P1-B 測項 7：entities.brands 有值時，resolved brand/applicant 正確。
# ---------------------------------------------------------------------------


def test_entities_brands_resolved_as_applicant_candidate():
    pipeline_result = _semantic_pipeline_result()
    pipeline_result["combined_semantic_result"]["entities"]["brands"] = ["維達股份有限公司"]
    assert main._extract_brand_only_applicant_candidate(pipeline_result) == "維達股份有限公司"


# ---------------------------------------------------------------------------
# P1-B 測項 8：brands 空、organizations 恰好唯一一筆，且是明確 brand-only
# 查詢情境，才可作為 applicant candidate。
# ---------------------------------------------------------------------------


def test_single_organization_used_as_applicant_candidate_when_brands_empty():
    pipeline_result = _semantic_pipeline_result()
    pipeline_result["combined_semantic_result"]["entities"]["organizations"] = ["維達股份有限公司"]
    assert main._extract_brand_only_applicant_candidate(pipeline_result) == "維達股份有限公司"


def test_multiple_organizations_are_not_used_ambiguously():
    pipeline_result = _semantic_pipeline_result()
    pipeline_result["combined_semantic_result"]["entities"]["organizations"] = ["維達股份有限公司", "衛生福利部"]
    assert main._extract_brand_only_applicant_candidate(pipeline_result) is None


# ---------------------------------------------------------------------------
# P1-B 測項 9：「衛福部說威望身寶寧有許可嗎？」——entities.products 已經有
# 「威望身寶寧」，衛福部（organizations）不得被當成 brand/applicant。
# ---------------------------------------------------------------------------


def test_organization_not_used_as_brand_when_product_already_identified():
    pipeline_result = _semantic_pipeline_result(products=["威望身寶寧"], text="衛福部說威望身寶寧有許可嗎？")
    pipeline_result["combined_semantic_result"]["entities"]["organizations"] = ["衛福部"]
    assert main._extract_brand_only_applicant_candidate(pipeline_result) is None


# ---------------------------------------------------------------------------
# P1-B 測項 10：「維達股份有限公司有健康食品許可的產品嗎？」端到端不得
# not_found，必須產生 production-compatible 的候選查詢流程（多候選時走
# 既有 confirmation_required，不自行擇一）。
# ---------------------------------------------------------------------------


def _weida_pipeline_result() -> dict:
    return {
        "original_input": {"text": "維達股份有限公司有健康食品許可的產品嗎？"},
        "combined_semantic_result": {
            "entities": {"products": [], "brands": [], "organizations": ["維達股份有限公司"]},
            "label_information": {"brand_name": None, "product_name": None},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": None, "product_name": None},
            "attempted_sources": ["neo4j_product(connected_no_match)", "neo4j_supplement_product(connected_no_match)"],
        },
    }


def _weida_candidates(count: int) -> list[dict]:
    return [
        {
            "record_type": "health_food_permit",
            "product_name": f"威望測試產品{i}",
            "matched_product_name": f"威望測試產品{i}",
            "matched_applicant": "維達股份有限公司",
            "license_no": f"衛署健食字第A0000{i}號",
        }
        for i in range(count)
    ]


def test_brand_only_query_with_multiple_candidates_is_ambiguous_not_not_found(monkeypatch):
    captured = {}

    def fake_run_product_retrieval(**kwargs):
        captured.update(kwargs)
        candidates = _weida_candidates(5)
        return {
            "status": "found",
            "source": "neo4j_product",
            "product": candidates[0],
            "candidates": candidates,
            "attempted_sources": ["neo4j_product"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = _weida_pipeline_result()
    main._attach_brand_only_product_candidate_lookup(pipeline_result)

    assert captured["brand_name"] == "維達股份有限公司"
    assert captured["product_name"] is None

    # 不得自行擇一宣稱單一 found（既有 ambiguous 慣例本來就不覆蓋
    # product_retrieval_stage 本身，改由 registration_fallback_stage／
    # generate_registration_report() 一起決定最終顯示的是
    # confirmation_required，不是 not_found 的結論文字，見下方斷言）。
    fallback_stage = pipeline_result["registration_fallback_stage"]
    assert fallback_stage["match_kind"] == "ambiguous"
    assert fallback_stage["strategy"] == "brand_only_applicant_lookup"
    assert fallback_stage["extracted_brand_name"] == "維達股份有限公司"

    from report_agent import generate_registration_report

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] == "confirmation_required"


def test_brand_only_query_with_single_candidate_is_found():
    def fake_run_product_retrieval(**kwargs):
        candidates = _weida_candidates(1)
        return {
            "status": "found",
            "source": "neo4j_product",
            "product": candidates[0],
            "candidates": candidates,
            "attempted_sources": ["neo4j_product"],
        }

    import unittest.mock

    with unittest.mock.patch.object(main, "run_product_retrieval", fake_run_product_retrieval):
        pipeline_result = _weida_pipeline_result()
        main._attach_brand_only_product_candidate_lookup(pipeline_result)

    assert pipeline_result["product_retrieval_stage"]["status"] == "found"
    assert pipeline_result["product_retrieval_stage"]["product"]["matched_applicant"] == "維達股份有限公司"


def test_brand_only_lookup_does_not_run_when_full_name_fallback_already_matched():
    """完整品名 fallback 已經 exact／ambiguous 時，不得重複觸發品牌 only 查詢。"""
    pipeline_result = _weida_pipeline_result()
    pipeline_result["registration_fallback_stage"] = {
        "strategy": "full_name_fallback",
        "match_kind": "exact",
        "fallback_product_query": "某產品",
        "extracted_brand_name": None,
        "extracted_product_name": None,
    }
    pipeline_result["product_retrieval_stage"]["status"] = "found"

    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "found", "source": "neo4j_product", "product": {}, "candidates": [], "attempted_sources": []}

    import unittest.mock

    with unittest.mock.patch.object(main, "run_product_retrieval", fake_run_product_retrieval):
        main._attach_brand_only_product_candidate_lookup(pipeline_result)

    assert called["count"] == 0


def test_brand_only_lookup_zero_candidates_keeps_not_found():
    def fake_run_product_retrieval(**kwargs):
        return {"status": "not_found", "source": None, "product": None, "candidates": [], "attempted_sources": []}

    import unittest.mock

    with unittest.mock.patch.object(main, "run_product_retrieval", fake_run_product_retrieval):
        pipeline_result = _weida_pipeline_result()
        main._attach_brand_only_product_candidate_lookup(pipeline_result)

    assert pipeline_result["product_retrieval_stage"]["status"] == "not_found"
    assert "registration_fallback_stage" not in pipeline_result


# ---------------------------------------------------------------------------
# 測項 11-15：既有功能不得 regression（本輪未修改 Interaction／backend
# severity／Profile／Scam／Product-SupplementProduct schema／HAS_EFFECT
# schema／Flex 大版型）。
# ---------------------------------------------------------------------------


def test_effect_query_golden_cases_not_regressed():
    for ingredient, effects in (
        ("DHA", ["促進腦部發育", "維持視力健康"]),
        ("紅麴", ["降低低密度膽固醇", "降低總膽固醇"]),
    ):
        pipeline_result = _semantic_pipeline_result(ingredients=[ingredient], products=[])
        pipeline_result["ingredient_effect_retrieval_stage"] = {
            "status": "found",
            "query_ingredient": ingredient,
            "matched_ingredient_name": ingredient,
            "effects": [{"name": name} for name in effects],
            "effect_count": len(effects),
            "source": "neo4j_ingredient_effect",
        }
        report = generate_effect_report(pipeline_result)
        assert set(report["effects"]) == set(effects)

    not_found_pipeline = _semantic_pipeline_result(ingredients=["葉黃素"], products=[])
    not_found_pipeline["ingredient_effect_retrieval_stage"] = {
        "status": "not_found",
        "query_ingredient": "葉黃素",
        "matched_ingredient_name": None,
        "effects": [],
        "effect_count": 0,
        "source": "neo4j_ingredient_effect",
    }
    report = generate_effect_report(not_found_pipeline)
    assert report["effect_status"] == "not_found"


def test_registration_golden_case_a_not_regressed():
    from report_agent import generate_registration_report

    pipeline_result = {
        "original_input": {"text": "威望身寶寧有健康食品許可嗎？"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": "neo4j_product",
            "product": {
                "record_type": "health_food_permit",
                "product_name": "威望身寶寧",
                "matched_product_name": "威望身寶寧",
                "matched_applicant": "維達股份有限公司",
                "license_no": "衛署健食字第A00001號",
                "health_food_permit_number": "衛署健食字第A00001號",
                "source_dataset_id": 6951,
                "source_info_id": 19,
            },
            "attempted_sources": ["neo4j_product"],
        },
        "registration_tfda_verification_stage": {
            "status": "found",
            "tfda_product": {
                "matched_product_name": "威望身寶寧",
                "matched_applicant": "維達股份有限公司",
                "health_food_permit_number": "衛署健食字第A00001號",
                "cache_updated_at": "2026-08-01",
            },
            "tfda_verification_attempted": True,
            "tfda_verification_status": "found",
            "tfda_verification_mode": "official_cache",
        },
    }
    report = generate_registration_report(pipeline_result)
    assert "健康食品許可" in report["conclusion_text"]
    assert report["matched_product_name"] == "威望身寶寧"


def test_interaction_pair_query_not_regressed():
    from report_agent import generate_interaction_report

    item = {
        "subject": "魚油",
        "predicate": "Contraindication_Supplement",
        "object": "紅麴",
        "interaction_category": "supplement",
        "reason_mechanism": "也具有抗凝血效果",
        "symptoms": "可能增加出血風險",
        "match_type": "exact",
        "source": "local_health_interaction_csv",
        "severity": "high",
    }
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "魚油和紅麴可以一起吃嗎？"},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial",
            "result": {
                "query": {"subjects": ["魚油", "紅麴"], "objects": [], "raw_text": "魚油和紅麴可以一起吃嗎？"},
                "interaction_results": [item],
                "potential_interactions": [item],
                "assessed_interactions": [item],
                "confirmed_interactions": [],
                "interaction_context_status": "pair_query",
                "interaction_risk_scope": "combination",
                "user_mentioned_items": ["魚油", "紅麴"],
                "confirmed_user_items": [],
                "negated_user_items": [],
                "requested_pair_items": ["魚油", "紅麴"],
            },
            "error": None,
        },
    }
    report = generate_interaction_report(pipeline_result)
    assert report["interaction_warnings"]


def test_scam_signal_detection_not_regressed():
    from report_agent import generate_demo_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "這個私訊購買的保健食品是真的嗎？可以相信嗎？"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": []},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True


def test_profile_negation_precedence_not_regressed():
    from report_agent import generate_demo_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "我沒有吃紅麴，只吃魚油"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["魚油", "紅麴"]},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {
                "query": {"subjects": ["魚油"], "objects": [], "raw_text": "我沒有吃紅麴，只吃魚油"},
                "interaction_results": [],
                "potential_interactions": [],
                "assessed_interactions": [],
                "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": ["魚油"],
                "confirmed_user_items": [],
                "negated_user_items": ["紅麴"],
                "requested_pair_items": [],
            },
            "error": None,
        },
        "user_profile_context": {
            "profile_available": True,
            "profile_source": "line_self_reported",
            "profile_last_reviewed_at": "2026-08-01T00:00:00+00:00",
            "current_supplements": ["紅麴"],
            "chronic_conditions": [],
            "allergies": [],
            "special_conditions": [],
            "medication_or_diet_notes": [],
        },
    }
    report = generate_demo_report(pipeline_result)
    assert report["confirmed_interactions"] == []
    assert report["interaction_score_contribution"] == 0
