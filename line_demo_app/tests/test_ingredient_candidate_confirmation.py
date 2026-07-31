"""迴歸測試：ingredient_query 的同品牌近似產品候選（confirmation_required）流程。

案例：使用者問「大研生醫德國頂級魚油有哪些成分」，既有嚴格查詢（Supabase →
Neo4j → TFDA，品名子字串比對）查無資料，但同品牌（大研生醫 <-> 大研生醫國際
股份有限公司，透過既有別名表）近似品名搜尋找到候選「大研德國極品魚油軟膠囊」。

規則：
- 近似命中不得回傳 found，也不得套用候選的成分／功效／用法。
- 確認前 verified_ingredients 必須為空。
- Flex 只顯示：「找到可能相符的產品」、候選品名／申請商／資料來源、
  「請確認完整品名或提供包裝照片」。
- 候選按鈕的 postback data 必須帶 stable_id，不可以只帶品名。
"""

from line_demo_app.report_agent import (
    generate_ingredient_report,
    generate_confirmed_ingredient_report,
)
from line_demo_app.templates import build_ingredient_flex

CANDIDATE = {
    "name": "大研德國極品魚油軟膠囊",
    "brand_or_applicant": "大研生醫國際股份有限公司",
    "source": "tfda",
    "stable_id": "tfda:衛部健食字第A00458號",
}


def _pipeline_result(product_stage: dict, candidates_stage: dict | None = None) -> dict:
    result = {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {
                "product_name": "德國頂級魚油",
                "brand_name": "大研生醫",
            },
            "claims": [],
        },
        "product_retrieval_stage": product_stage,
    }
    if candidates_stage is not None:
        result["product_similar_candidates_stage"] = candidates_stage
    return result


def test_confirmation_required_when_similar_candidate_found():
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        },
        candidates_stage={"status": "found", "source": "tfda", "candidates": [CANDIDATE]},
    )

    report = generate_ingredient_report(pipeline_result)

    assert report["match_status"] == "confirmation_required"
    assert report["candidate_products"] == [CANDIDATE]
    # 規則 10：確認前 verified_ingredients 必須為空。
    assert report["verified_ingredients"] == []
    # 規則 4：近似命中不得套用候選的成分／功效／用法。
    assert report["ingredients"] == ["目前未取得可驗證的成分資料。"]


def test_no_similar_candidate_keeps_existing_not_found_behavior():
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        },
        candidates_stage={"status": "not_found", "source": None, "candidates": []},
    )

    report = generate_ingredient_report(pipeline_result)

    assert report.get("match_status") is None
    assert report.get("candidate_products") == []
    assert report["verified_ingredients"] == []


def test_exact_match_still_returns_found_and_is_not_confirmation_required():
    """驗收：完全匹配維持 found（不受本次新增流程影響）。"""
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "大研德國極品魚油軟膠囊",
                "brand_name": "大研生醫國際股份有限公司",
                "ingredients": ["EPA", "DHA"],
            },
            "attempted_sources": ["supabase"],
        },
    )

    report = generate_ingredient_report(pipeline_result)

    assert report.get("match_status") != "confirmation_required"
    assert report["verified_ingredients"] == ["EPA", "DHA"]
    assert report["ingredients"] == ["EPA", "DHA"]


def test_flex_confirmation_required_shows_required_text_and_no_candidate_ingredients():
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        },
        candidates_stage={"status": "found", "source": "tfda", "candidates": [CANDIDATE]},
    )
    report = generate_ingredient_report(pipeline_result)
    flex = build_ingredient_flex(report)

    flex_text = "\n".join(
        content.get("text", "")
        for box in flex["body"]["contents"]
        for content in ([box] if box.get("type") == "text" else box.get("contents", []))
        if isinstance(content, dict)
    )

    assert "找到可能相符的產品" in flex_text
    assert "大研德國極品魚油軟膠囊" in flex_text
    assert "大研生醫國際股份有限公司" in flex_text
    assert "請確認完整品名或提供包裝照片" in flex_text


def test_flex_confirmation_button_postback_data_carries_stable_id_not_just_name():
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        },
        candidates_stage={"status": "found", "source": "tfda", "candidates": [CANDIDATE]},
    )
    report = generate_ingredient_report(pipeline_result)
    flex = build_ingredient_flex(report)

    def _find_postback_actions(node):
        found = []
        if isinstance(node, dict):
            if node.get("type") == "postback" or (node.get("action") or {}).get("type") == "postback":
                found.append(node)
            for value in node.values():
                found.extend(_find_postback_actions(value))
        elif isinstance(node, list):
            for item in node:
                found.extend(_find_postback_actions(item))
        return found

    postback_nodes = _find_postback_actions(flex)
    assert postback_nodes, "應該要有 postback 按鈕"

    all_data_values = []
    for node in postback_nodes:
        action = node.get("action", node)
        data = action.get("data", "")
        all_data_values.append(data)

    assert any("stable_id=tfda%3A" in data or "stable_id=tfda:" in data or CANDIDATE["stable_id"] in data for data in all_data_values)
    # 不可以只帶品名（沒有 stable_id 就無法精確取得同一產品）。
    assert not any(data == CANDIDATE["name"] for data in all_data_values)


def test_generate_confirmed_ingredient_report_uses_verified_product_data():
    """使用者點選「確認此產品」後，以 stable_id 精確取得的產品資料要能正常
    產生已驗證的成分報告（不是 confirmation_required 狀態）。
    """
    confirmed_product = {
        "product_name": "大研德國極品魚油軟膠囊",
        "brand_name": "大研生醫國際股份有限公司",
        "ingredients": ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"],
        "license_no": "衛部健食字第A00458號",
    }

    report = generate_confirmed_ingredient_report(confirmed_product)

    assert report.get("match_status") != "confirmation_required"
    assert report["verified_ingredients"] == ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"]
    assert report["ingredients"] == ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"]
    assert report["product_name"] == "大研德國極品魚油軟膠囊"
    assert report["brand_name"] == "大研生醫國際股份有限公司"
