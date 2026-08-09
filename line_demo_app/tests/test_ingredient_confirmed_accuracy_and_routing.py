"""迴歸測試：ingredient_query 確認產品後的回答精準度、候選卡資料狀態顯示、
以及跳過不必要的交互作用檢索。

背景：
1. 確認產品卡把「申請商」（applicant/company）誤標成「品牌」（例如
   food_registration_records 這類本來就沒有獨立品牌欄位的資料表，adapter
   只能把申請商填進 brand_name）。
2. exact_found_without_ingredients（狀態 C，已確認產品身分但這筆紀錄沒有
   成分表）沿用了容易誤導的舊文字，且沒有嘗試用「同一產品身分」（許可證
   字號或品名＋申請商完全相同）補充成分資料。
3. confirmation_required 候選卡沒有標示每筆候選的許可證／成分資料狀態。
4. ingredient_query／registration_query 意圖不需要交互作用檢索
   （Contraindication_Drug／Food／Supplement），但實際上仍會執行。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import (
    _resolve_brand_and_applicant,
    classify_ingredient_enrichment_match,
    generate_confirmed_ingredient_report,
    generate_ingredient_report,
)
from templates import build_ingredient_flex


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
# 規則一：品牌／申請商語意分離。
# ---------------------------------------------------------------------------


def test_applicant_only_does_not_display_as_brand():
    """測試 1：applicant 有值、brand 空值時，不得顯示「品牌」。"""
    trusted_brand, applicant = _resolve_brand_and_applicant(
        {"brand_name": None, "matched_applicant": "大研生醫國際股份有限公司"}
    )
    assert trusted_brand is None
    assert applicant == "大研生醫國際股份有限公司"


def test_applicant_displayed_as_applicant_label_in_flex():
    """測試 2：applicant 顯示為「申請商」。"""
    confirmed_product = {
        "product_name": "日本大研頂級魚油軟膠囊",
        "brand_name": "大研生醫國際股份有限公司",
        "matched_applicant": "大研生醫國際股份有限公司",
        "ingredients": ["EPA", "DHA"],
    }
    report = generate_confirmed_ingredient_report(confirmed_product)
    assert report["brand_name"] is None
    assert report["applicant_name"] == "大研生醫國際股份有限公司"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "申請商：大研生醫國際股份有限公司" in flex_text
    assert "品牌：大研生醫國際股份有限公司" not in flex_text


def test_brand_and_applicant_both_present_show_two_separate_lines():
    """測試 3：brand 與 applicant 都有值（且不同）時分成兩列。"""
    confirmed_product = {
        "product_name": "測試魚油軟膠囊",
        "brand_name": "大研生醫",
        "matched_applicant": "大研生醫國際股份有限公司",
        "ingredients": ["EPA"],
    }
    report = generate_confirmed_ingredient_report(confirmed_product)
    assert report["brand_name"] == "大研生醫"
    assert report["applicant_name"] == "大研生醫國際股份有限公司"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "品牌：大研生醫" in flex_text
    assert "申請商：大研生醫國際股份有限公司" in flex_text


def test_does_not_infer_brand_just_because_company_name_exists():
    """測試 4：不得因公司名稱存在就推論品牌——brand_name 與申請商正規化後
    相同時（常見於食品一般登記表，只能把申請商填進 brand_name），不得同時
    顯示成品牌。
    """
    trusted_brand, applicant = _resolve_brand_and_applicant(
        {"brand_name": "大研生醫國際股份有限公司", "matched_applicant": "大研生醫國際股份有限公司"}
    )
    assert trusted_brand is None
    assert applicant == "大研生醫國際股份有限公司"

    confirmed_product = {
        "product_name": "日本大研頂級魚油軟膠囊",
        "brand_name": "大研生醫國際股份有限公司",
        "matched_applicant": "大研生醫國際股份有限公司",
        "ingredients": ["EPA", "DHA"],
    }
    report = generate_confirmed_ingredient_report(confirmed_product)
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "品牌：" not in flex_text
    assert "申請商：大研生醫國際股份有限公司" in flex_text


# ---------------------------------------------------------------------------
# 規則二／三：exact_found_without_ingredients 狀態文字與官方功效只作為補充。
# ---------------------------------------------------------------------------


def _a00458_confirmed_no_ingredients_product() -> dict:
    return {
        "product_name": "大研德國極品魚油軟膠囊",
        "brand_name": None,
        "matched_applicant": "大研生醫國際股份有限公司",
        "matched_product_name": "大研德國極品魚油軟膠囊",
        "ingredients": [],
        "health_food_permit_number": "衛部健食字第A00458號",
        "approved_health_claim_categories": ["調節血脂"],
        "approved_health_claim_text": "",
    }


def _fake_enrichment_not_found(**kwargs):
    return {
        "status": "not_found",
        "selected_source": None,
        "match_basis": None,
        "product": None,
        "sources_attempted": ["tfda", "neo4j"],
        "source_results": {
            "tfda": {"status": "not_found", "product": None, "match_basis": None},
            "neo4j": {"status": "not_found", "product": None, "match_basis": None},
        },
    }


def test_exact_found_without_ingredients_uses_required_wording(monkeypatch):
    """規則十五：確認產品本身沒有成分，且 TFDA／Neo4j 補查也真的查無資料時
    （狀態 C），必須明確表達「產品身分已確認，但查無可確認成分」。
    """
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_not_found)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _a00458_confirmed_no_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["ingredient_display_state"] == "C"
    assert report["conclusion_text"] == "已找到這項產品，但目前可查詢的資料未提供可確認的成分內容。"
    assert report["key_points"][0] == "目前可查詢的資料未提供可確認的成分內容。"
    assert "官方核准保健功效類別：調節血脂" in report["key_points"]

    banned_phrases = [
        "本次未能辨識出明確的成分",
        "AI 無法辨識成分",
        "已找到成分與功效",
        "成分資訊詢問",
    ]
    for phrase in banned_phrases:
        assert phrase not in report["conclusion_text"]
        assert phrase not in report["ai_summary"]

    # 純文字情境（本測試未設定 input_type，預設走文字情境）：不得直接命令
    # 拍照、不得假設使用者手邊有實體產品，也不得只提供拍照這一個選項。
    recommendation_text = "".join(report["recommendations"])
    assert "請拍攝包裝背面" not in recommendation_text
    assert "許可證字號" in recommendation_text or "產品名稱" in recommendation_text


def test_approved_health_claims_do_not_replace_conclusion_and_keep_fixed_title(monkeypatch):
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_not_found)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _a00458_confirmed_no_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    # 官方功效不得取代成分回答（不得出現在主結論裡）。
    assert "調節血脂" not in report["conclusion_text"]
    assert report["approved_health_claim_categories"] == ["調節血脂"]

    flex = build_ingredient_flex(report)
    titles = []

    def _walk(node):
        if isinstance(node, dict):
            if node.get("type") == "box" and isinstance(node.get("contents"), list) and node["contents"]:
                first = node["contents"][0]
                if isinstance(first, dict) and first.get("type") == "text" and first.get("weight") == "bold":
                    titles.append(first.get("text"))
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(flex.get("body", {}))
    assert "官方核准保健功效類別" in titles
    flex_text = _flex_text(flex)
    assert "調節血脂" in flex_text
    # 不得改寫為「產品可以治療／改善／預防／根治疾病」這種正面療效宣稱
    # （明確標示「不代表可以單獨治療疾病」這種否定句是允許、甚至是規則十
    # 要求的必要提醒，不算違規宣稱，因此檢查完整宣稱片語而不是裸字元）。
    banned_claims = [
        "可以治療",
        "一定能",
        "可以預防",
        "可以改善",
        "根治",
        "保證有效",
    ]
    for banned in banned_claims:
        assert banned not in flex_text


# ---------------------------------------------------------------------------
# 規則四：同一產品身分補充查詢，嚴格依許可證字號或品名＋申請商完全相同。
# ---------------------------------------------------------------------------


def test_enrichment_matches_by_permit_number():
    retrieval_result = {
        "status": "found",
        "source": "tfda",
        "candidates": [
            {
                "product_name": "大研德國極品魚油軟膠囊",
                "matched_product_name": "大研德國極品魚油軟膠囊",
                "matched_applicant": "大研生醫國際股份有限公司",
                "health_food_permit_number": "衛部健食字第A00458號",
                "ingredients": ["EPA", "DHA"],
                "record_source": "tfda",
            }
        ],
    }
    result = classify_ingredient_enrichment_match(
        permit_number="衛部健食字第A00458號",
        product_name="大研德國極品魚油軟膠囊",
        applicant="大研生醫國際股份有限公司",
        retrieval_result=retrieval_result,
    )
    assert result["match_basis"] == "permit_number"
    assert result["matched_product"]["ingredients"] == ["EPA", "DHA"]


def test_enrichment_does_not_apply_different_products_ingredients():
    """規則四／案例 A：不得把「日本大研頂級魚油軟膠囊」的成分套給「大研德國
    極品魚油軟膠囊」——兩者許可證字號不同、品名也不同。
    """
    retrieval_result = {
        "status": "found",
        "source": "supabase",
        "candidates": [
            {
                "product_name": "日本大研頂級魚油軟膠囊",
                "matched_product_name": "日本大研頂級魚油軟膠囊",
                "matched_applicant": "大研生醫國際股份有限公司",
                "health_food_permit_number": None,
                "ingredients": ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"],
                "record_source": "supabase",
            }
        ],
    }
    result = classify_ingredient_enrichment_match(
        permit_number="衛部健食字第A00458號",
        product_name="大研德國極品魚油軟膠囊",
        applicant="大研生醫國際股份有限公司",
        retrieval_result=retrieval_result,
    )
    assert result["match_basis"] is None
    assert result["matched_product"] is None


def test_enrichment_attach_populates_official_component_items_via_main(monkeypatch):
    """規則四／六／七／八／十二：確認產品沒有成分時，改呼叫
    run_exact_product_ingredient_enrichment()（不是 run_product_retrieval()），
    TFDA 命中後填入 official_component_items，不直接併入 verified_ingredients
    （那是完整成分欄位語意，TFDA 的保健功效相關成分不是完整成分表）。
    """
    captured = {}

    def fake_run_exact_product_ingredient_enrichment(permit_number, product_name, applicant):
        captured["permit_number"] = permit_number
        captured["product_name"] = product_name
        captured["applicant"] = applicant
        tfda_product = {
            "product_name": "大研德國極品魚油軟膠囊",
            "matched_product_name": "大研德國極品魚油軟膠囊",
            "matched_applicant": "大研生醫國際股份有限公司",
            "health_food_permit_number": "衛部健食字第A00458號",
            "ingredients": ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"],
            "record_source": "tfda",
            "source_url": "http://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?nodeID=162&id=1566",
            "cache_updated_at": "2026-07-31",
        }
        return {
            "status": "found",
            "selected_source": "tfda",
            "match_basis": "permit_number",
            "product": tfda_product,
            "sources_attempted": ["tfda", "neo4j"],
            "source_results": {
                "tfda": {"status": "found", "product": tfda_product, "match_basis": "permit_number"},
                "neo4j": {"status": "not_found", "product": None, "match_basis": None},
            },
        }

    monkeypatch.setattr(
        main, "run_exact_product_ingredient_enrichment", fake_run_exact_product_ingredient_enrichment
    )

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _a00458_confirmed_no_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)

    # 補充查詢用確認產品自己的許可證字號／品名／申請商，不夾帶其他寬鬆條件。
    assert captured["permit_number"] == "衛部健食字第A00458號"
    assert captured["product_name"] == "大研德國極品魚油軟膠囊"
    assert captured["applicant"] == "大研生醫國際股份有限公司"

    stage = pipeline_result["ingredient_enrichment_stage"]
    assert stage["attempted"] is True
    assert stage["status"] == "found"
    assert stage["match_basis"] == "permit_number"
    assert stage["selected_source"] == "tfda"
    assert stage["sources_attempted"] == ["tfda", "neo4j"]

    report = generate_ingredient_report(pipeline_result)
    # TFDA 的「保健功效相關成分」不是完整成分表，不得併入 verified_ingredients。
    assert report["verified_ingredients"] == []
    assert report["ingredient_display_state"] == "F"
    assert report["ingredient_enrichment_attempted"] is True
    assert report["ingredient_enrichment_status"] == "found"
    assert report["ingredient_enrichment_match_basis"] == "permit_number"
    assert report["ingredient_enrichment_selected_source"] == "tfda"
    assert report["ingredient_data_scope"] == "health_effect_related_components"
    codes = [item["code"] for item in report["official_component_items"]]
    assert codes == ["EPA", "DHA"]
    # 原始確認產品的品名／許可證仍以確認結果為準，不被補充查詢覆寫。
    assert report["product_name"] == "大研德國極品魚油軟膠囊"
    assert report["health_food_permit_number"] == "衛部健食字第A00458號"


def test_enrichment_not_found_keeps_state_c_and_debug_fields(monkeypatch):
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_not_found)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _a00458_confirmed_no_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["ingredient_display_state"] == "C"
    assert report["verified_ingredients"] == []
    assert report["ingredient_enrichment_attempted"] is True
    assert report["ingredient_enrichment_status"] == "not_found"
    assert report["ingredient_enrichment_match_basis"] is None


def test_enrichment_skipped_when_confirmed_product_already_has_ingredients(monkeypatch):
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "candidates": [], "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "測試產品",
                "ingredients": ["EPA"],
                "health_food_permit_number": "衛部健食字第A00001號",
            },
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)

    assert called["count"] == 0
    assert "ingredient_enrichment_stage" not in pipeline_result


# ---------------------------------------------------------------------------
# 規則五：候選卡新增資料狀態顯示。
# ---------------------------------------------------------------------------


def _pipeline_with_candidates(candidates: list[dict]) -> dict:
    return {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {"product_name": "德國頂級魚油", "brand_name": "大研生醫"},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": "大研生醫", "product_name": "德國頂級魚油"},
            "attempted_sources": ["supabase(connected_no_match)"],
        },
        "product_similar_candidates_stage": {"status": "found", "source": "supabase", "candidates": candidates},
    }


def test_candidate_card_shows_permit_and_ingredient_data_status():
    """候選階段從未做過 TFDA 官方核對、也從未查過成分，因此：
    - 沒有有效許可證字號的候選必須顯示「目前未取得」，不得顯示「未查到」
      （「未查到」代表已經實際查過官方資料且確認沒有）。
    - 沒有明確 ingredient_availability 欄位的候選必須顯示「確認產品後
      查詢」，不得顯示「目前未收錄」（那會讓使用者誤以為資料庫真的沒有
      收錄，但其實只是候選階段還沒查）。
    """
    candidates = [
        {
            "name": "大研德國極品魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
        {
            "name": "日本大研頂級魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_23:1139089269",
        },
    ]
    report = generate_ingredient_report(_pipeline_with_candidates(candidates))
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "健康食品許可證：衛部健食字第A00458號" in flex_text
    assert "健康食品許可證：目前未取得" in flex_text
    assert "健康食品許可證：未查到" not in flex_text
    # 規則：候選紀錄本身沒有 ingredient_availability 欄位時，不得顯示
    # 「目前未收錄」（會誤導成「資料庫沒有」），必須顯示「確認產品後查詢」。
    assert flex_text.count("成分資料：確認產品後查詢") == 2
    assert "成分資料：已收錄" not in flex_text
    assert "成分資料：目前未收錄" not in flex_text


def test_candidate_ranking_still_prioritizes_identity_similarity_not_ingredient_data():
    """規則五：候選排序仍以身分相似度／品牌一致性／許可證／完整度為準，不得
    把「有成分資料」排到最前面。"""
    candidates = [
        {
            "name": "日本大研頂級魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_23:1139089269",
        },
        {
            "name": "大研德國極品魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
    ]
    report = generate_ingredient_report(_pipeline_with_candidates(candidates))
    # 去重不改變候選相對順序（本案例來源不同的兩筆候選不會被去重）。
    ordered_names = [c["name"] for c in report["candidate_products"]]
    assert ordered_names == ["日本大研頂級魚油軟膠囊", "大研德國極品魚油軟膠囊"]


# ---------------------------------------------------------------------------
# 規則七：registration_query 跳過交互作用檢索。
#
# ingredient_query 本輪起「不再」跳過交互作用檢索（P0 修正：一般保健品／
# 成分類別查詢，例如「魚油有哪些注意事項」，會被判為 ingredient_query，
# report_agent.generate_ingredient_report() 的一般成分分支需要依賴知識庫
# 查到的一般注意事項資料，因此 ingredient_query 現在也要執行交互作用檢索）。
# ---------------------------------------------------------------------------


def test_ingredient_query_now_calls_interaction_checker_for_generic_supplement_support(monkeypatch):
    """P0 迴歸：ingredient_query 不再跳過交互作用檢索，讓一般成分／保健品
    查詢（沒有具體產品）也能查到知識庫裡的一般注意事項資料。
    """
    captured = {}

    def fake_analyze_user_text_or_link(user_text, include_knowledge_retrieval=None):
        captured["include_knowledge_retrieval"] = include_knowledge_retrieval
        return {"combined_semantic_result": {}, "product_retrieval_stage": {"status": "skipped"}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", fake_analyze_user_text_or_link)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)

    main._run_text_analysis_and_push("user-1", "魚油有哪些注意事項", "ingredient_query")

    assert captured["include_knowledge_retrieval"] is True


def test_registration_query_does_not_call_interaction_checker(monkeypatch):
    captured = {}

    def fake_analyze_user_text_or_link(user_text, include_knowledge_retrieval=None):
        captured["include_knowledge_retrieval"] = include_knowledge_retrieval
        return {"original_input": {"text": user_text}, "combined_semantic_result": {}, "product_retrieval_stage": {"status": "skipped"}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", fake_analyze_user_text_or_link)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)

    main._run_text_analysis_and_push("user-1", "雙鶴極品靈芝有登記合法嗎", "registration_query")

    assert captured["include_knowledge_retrieval"] is False


def test_interaction_query_still_calls_interaction_checker(monkeypatch):
    captured = {}

    def fake_analyze_user_text_or_link(user_text, include_knowledge_retrieval=None):
        captured["include_knowledge_retrieval"] = include_knowledge_retrieval
        return {"combined_semantic_result": {}, "product_retrieval_stage": {"status": "skipped"}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", fake_analyze_user_text_or_link)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)

    main._run_text_analysis_and_push("user-1", "魚油可以跟抗凝血藥一起吃嗎", "interaction_query")

    assert captured["include_knowledge_retrieval"] is True


def test_safety_query_still_calls_interaction_checker(monkeypatch):
    captured = {}

    def fake_analyze_user_text_or_link(user_text, include_knowledge_retrieval=None):
        captured["include_knowledge_retrieval"] = include_knowledge_retrieval
        return {"combined_semantic_result": {}, "product_retrieval_stage": {"status": "skipped"}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", fake_analyze_user_text_or_link)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)

    main._run_text_analysis_and_push("user-1", "這個產品可以安心吃嗎", "safety_query")

    assert captured["include_knowledge_retrieval"] is True


def test_analyze_user_text_or_link_forwards_include_knowledge_retrieval_flag(monkeypatch):
    import researcher_agent

    captured = {}

    def fake_run_research_pipeline(**kwargs):
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(researcher_agent, "run_research_pipeline", fake_run_research_pipeline)
    researcher_agent.analyze_user_text_or_link("測試文字", include_knowledge_retrieval=False)

    assert captured["include_knowledge_retrieval"] is False
