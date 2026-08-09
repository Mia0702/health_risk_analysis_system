"""迴歸測試：ingredient_query 候選卡（confirmation_required）的資料狀態文字
修正，以及 include_knowledge_retrieval 的影響範圍確認。

背景：
1. candidate_products（find_similar_by_brand() 回傳的輕量候選）本來就不
   攜帶 ingredients，上一輪誤把「候選階段沒有這個欄位」等同於「資料庫沒有
   收錄」，固定顯示「成分資料：目前未收錄」，這是誤導：候選階段根本還沒
   查過成分，不代表資料庫真的沒有。
2. 候選階段也從未對 TFDA 做過官方核對，沒有許可證字號時顯示「未查到」
   同樣是誤導（「未查到」代表已經實際查過且確認沒有）。
3. 需要確認 include_knowledge_retrieval=False 只關閉交互作用檢索，不影響
   ingredient_query 需要的產品查詢／候選搜尋。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import generate_ingredient_report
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


# ---------------------------------------------------------------------------
# 測試 1／2：候選缺少 ingredients／ingredient_availability 欄位時的文字。
# ---------------------------------------------------------------------------


def test_candidate_without_ingredients_key_does_not_show_not_collected():
    """測試 1：候選缺少 ingredients 欄位時，不得顯示「成分資料：目前未收錄」。"""
    candidates = [
        {
            "name": "大研德國極品魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
    ]
    report = generate_ingredient_report(_pipeline_with_candidates(candidates))
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "成分資料：目前未收錄" not in flex_text


def test_candidate_without_availability_info_shows_confirm_to_query():
    """測試 2：候選缺少成分可用性資訊時，顯示「成分資料：確認產品後查詢」。"""
    candidates = [
        {
            "name": "大研德國極品魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
    ]
    report = generate_ingredient_report(_pipeline_with_candidates(candidates))
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "成分資料：確認產品後查詢" in flex_text


def test_candidate_with_explicit_ingredient_availability_field():
    """規則二：只有候選物件具有明確、可驗證的 ingredient_availability 欄位
    時，才可以顯示「已收錄」／「目前未收錄」。
    """
    candidates = [
        {
            "name": "有成分資料的候選",
            "brand_or_applicant": "測試公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00001號",
            "ingredient_availability": True,
        },
        {
            "name": "確認沒有成分資料的候選",
            "brand_or_applicant": "測試公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00002號",
            "ingredient_availability": False,
        },
    ]
    report = generate_ingredient_report(_pipeline_with_candidates(candidates))
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "成分資料：已收錄" in flex_text
    assert "成分資料：目前未收錄" in flex_text
    assert "成分資料：確認產品後查詢" not in flex_text


# ---------------------------------------------------------------------------
# 測試 3：日本大研魚油即使確認後有成分，候選階段也不得錯誤顯示「目前未收錄」。
# ---------------------------------------------------------------------------


def test_riben_dayan_fish_oil_candidate_stage_does_not_claim_not_collected():
    """日本大研頂級魚油軟膠囊確認後其實有完整成分（FISH OIL／DHA／維生素D3
    等，見上一輪真實查詢結果），但候選階段（尚未確認）不能預先斷言
    「已收錄」或「目前未收錄」，只能誠實顯示「確認產品後查詢」。
    """
    candidates = [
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

    assert "日本大研頂級魚油軟膠囊" in flex_text
    assert "成分資料：確認產品後查詢" in flex_text
    assert "成分資料：目前未收錄" not in flex_text
    assert "成分資料：已收錄" not in flex_text


# ---------------------------------------------------------------------------
# 測試 4／5：候選許可證狀態文字。
# ---------------------------------------------------------------------------


def test_candidate_with_valid_permit_shows_permit_number():
    """測試 4：候選有有效許可證時正確顯示字號。"""
    candidates = [
        {
            "name": "大研德國極品魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
    ]
    report = generate_ingredient_report(_pipeline_with_candidates(candidates))
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "健康食品許可證：衛部健食字第A00458號" in flex_text


def test_candidate_without_valid_permit_shows_not_yet_obtained_not_not_found():
    """測試 5：候選沒有有效許可證且未完成官方核對時，顯示「目前未取得」，
    不得顯示「未查到」。
    """
    candidates = [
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

    assert "健康食品許可證：目前未取得" in flex_text
    assert "健康食品許可證：未查到" not in flex_text


# ---------------------------------------------------------------------------
# 測試 8／9：include_knowledge_retrieval 只影響交互作用檢索，不影響
# ingredient_query 需要的產品查詢與候選搜尋。
# ---------------------------------------------------------------------------


def test_ingredient_query_still_runs_product_and_candidate_retrieval(monkeypatch):
    """測試 9：ingredient_query 仍正常執行產品與候選查詢，且（P0 修正後）
    include_knowledge_retrieval 現在傳 True，不得因此關閉候選搜尋等既有行為。
    """
    captured = {}

    def fake_analyze_user_text_or_link(user_text, include_knowledge_retrieval=None):
        captured["include_knowledge_retrieval"] = include_knowledge_retrieval
        return {
            "combined_semantic_result": {
                "entities": {},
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
        }

    candidate_search_called = {"count": 0}

    def fake_find_similar_brand_candidates(**kwargs):
        candidate_search_called["count"] += 1
        return {
            "status": "found",
            "source": "supabase",
            "candidates": [
                {
                    "name": "大研德國極品魚油軟膠囊",
                    "brand_or_applicant": "大研生醫國際股份有限公司",
                    "source": "supabase",
                    "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
                }
            ],
        }

    monkeypatch.setattr(main, "analyze_user_text_or_link", fake_analyze_user_text_or_link)
    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)

    main._run_text_analysis_and_push("user-1", "大研生醫德國頂級魚油有哪些成分", "ingredient_query")

    # P0 修正：ingredient_query 不再跳過交互作用檢索（一般保健品／成分類別
    # 查詢需要用到），include_knowledge_retrieval 現在傳 True。
    assert captured["include_knowledge_retrieval"] is True
    # 候選搜尋（依賴 pipeline 回傳的 product_retrieval_stage／
    # combined_semantic_result）仍正常執行，沒有被一併關閉。
    assert candidate_search_called["count"] == 1
