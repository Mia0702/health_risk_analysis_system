"""迴歸測試：

1. ingredient_query 狀態 D（not_found）不得顯示「已辨識產品」，即使 AI 從
   使用者句子抽出品牌或產品名稱也一樣；花青素案例只能顯示為「使用者提及、
   尚未驗證」。
2. 真實 LINE 畫面中「日本大研頂級魚油軟膠囊」候選重複出現的問題：兩筆候選
   去重後只顯示一次，且去重後保留的 stable_id 仍可用來精確取回產品
   （postback 機制不變）。
"""

from line_demo_app.report_agent import generate_ingredient_report
from line_demo_app.templates import build_ingredient_flex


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


def _visible_text(flex: dict) -> str:
    collected: list[str] = []

    def _walk(node):
        if isinstance(node, dict):
            if node.get("type") == "text" and isinstance(node.get("text"), str):
                collected.append(node["text"])
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(flex)
    return "\n".join(collected)


# ---------------------------------------------------------------------------
# 規則 7／8／9：retrieval=not_found 時（即使 AI 抽出品牌或產品名稱）狀態仍為
# D，不得顯示「已辨識產品」；花青素只能顯示為使用者提及、尚未驗證。
# ---------------------------------------------------------------------------


def test_purple_pigment_case_not_found_stays_state_d_and_hides_recognized_product_wording():
    pipeline_result = {
        "original_input": {"text": "英屬皇家坎伯蘭超級花青素軟膠囊有哪些成分"},
        "combined_semantic_result": {
            "entities": {"products": ["英屬皇家坎伯蘭超級花青素軟膠囊"], "ingredients": ["花青素"], "brands": ["英屬皇家坎伯蘭"]},
            "label_information": {
                "product_name": "超級花青素軟膠囊",
                "brand_name": "英屬皇家坎伯蘭",
                "active_or_key_ingredients": ["花青素"],
            },
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": "英屬皇家坎伯蘭", "product_name": "超級花青素軟膠囊"},
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }

    report = generate_ingredient_report(pipeline_result)

    # 規則 7：即使 AI 抽出了品牌／產品名稱，retrieval 不是 found，狀態仍為 D。
    assert report["product_retrieval_status"] != "found"
    assert report["conclusion_text"] == "目前查不到這項產品的可驗證成分資料。"
    assert report["verified_ingredients"] == []
    assert report["active_ingredients"] == []

    # 規則 9：花青素只能顯示為使用者提及、尚未驗證。
    assert report["user_mentioned_ingredients"] == ["花青素"]
    assert report["user_mentioned_ingredients_note"] == "使用者提及成分：花青素（尚未經資料來源確認）"

    flex = build_ingredient_flex(report)
    visible_text = _visible_text(flex)

    # 規則 8：不得顯示「已辨識產品」。
    assert "已辨識產品" not in visible_text
    assert "您輸入的產品名稱" in visible_text
    assert "使用者提及成分：花青素（尚未經資料來源確認）" in visible_text
    # 花青素不得以「已驗證主要成分」的姿態出現（不在主要營養／機能成分區塊）。
    assert "主要營養／機能成分" not in visible_text


# ---------------------------------------------------------------------------
# 規則 10／11：兩筆「日本大研頂級魚油軟膠囊」候選只顯示一次；去重後保留的
# stable_id 仍可精確取回產品。
# ---------------------------------------------------------------------------


def _pipeline_with_duplicate_riben_dayan_candidates() -> dict:
    # 真實 LINE 畫面中觀察到的兩筆候選：同一產品名稱＋同一申請商，但分屬
    # Supabase 不同資料表（food_registration_records_23／24），因此
    # stable_id 不同、沒有健康食品許可證字號（一般食品登記）。
    candidates = [
        {
            "name": "日本大研頂級魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_23:1139089269",
        },
        {
            "name": "日本大研頂級魚油軟膠囊",
            "brand_or_applicant": "大研生醫國際股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_24:1139089269",
        },
    ]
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
        "product_similar_candidates_stage": {
            "status": "found",
            "source": "supabase",
            "candidates": candidates,
        },
    }


def test_duplicate_riben_dayan_candidates_shown_only_once():
    report = generate_ingredient_report(_pipeline_with_duplicate_riben_dayan_candidates())

    assert report["match_status"] == "confirmation_required"
    assert len(report["candidate_products"]) == 1

    flex = build_ingredient_flex(report)
    visible_text = _visible_text(flex)
    assert visible_text.count("日本大研頂級魚油軟膠囊") == 1


def test_deduped_candidate_stable_id_is_one_of_the_original_candidates_and_still_precise():
    """去重不得合併不同候選的成分資料，也不得改變 stable_id／postback 格式；
    保留下來的 stable_id 必須是原始候選之一，才能在使用者點選「確認此產品」
    後精確取回同一筆產品。
    """
    original_stable_ids = {
        "supabase:food_registration_records_23:1139089269",
        "supabase:food_registration_records_24:1139089269",
    }
    report = generate_ingredient_report(_pipeline_with_duplicate_riben_dayan_candidates())

    kept_stable_id = report["candidate_products"][0]["stable_id"]
    assert kept_stable_id in original_stable_ids

    flex = build_ingredient_flex(report)

    def _find_postback_data(node):
        found = []
        if isinstance(node, dict):
            action = node.get("action")
            if isinstance(action, dict) and action.get("type") == "postback":
                found.append(action.get("data", ""))
            for value in node.values():
                found.extend(_find_postback_data(value))
        elif isinstance(node, list):
            for item in node:
                found.extend(_find_postback_data(item))
        return found

    postback_data_values = _find_postback_data(flex)
    assert len(postback_data_values) == 1
    assert postback_data_values[0] == f"action=confirm_ingredient_product&stable_id={kept_stable_id}"
