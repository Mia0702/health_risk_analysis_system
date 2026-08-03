"""迴歸測試：ingredient_query 在產品查無時，不得把 entities／label_information
萃取到的成分詞彙當作 active_ingredients（主要成分）顯示。

失敗案例：「英屬皇家坎伯蘭超級花青素軟膠囊有哪些成分」，Supabase、Neo4j、TFDA
三個來源皆查無這項產品（product_retrieval_stage.status == "not_found"），但語意
萃取仍會從使用者輸入辨識出 label_information.active_or_key_ingredients=["花青素"]。
原本 generate_ingredient_report() 不論查詢結果如何，一律把
label_information.active_or_key_ingredients 當作 active_ingredients，導致查無
產品時仍顯示「主要成分：花青素」，讓使用者誤以為這是資料庫查證過的成分。

規則：
1. retrieval 未 found 時，entities／使用者輸入中的成分不得進入 active_ingredients
   或「主要成分」區塊。
2. 這些詞只能放入 user_mentioned_ingredients。
3. 顯示：「使用者提及成分：花青素（尚未經資料來源確認）」。
4. verified_ingredients、active_ingredients 只能來自產品資料或已驗證包裝標示。
5. confirmation_required 與 found 行為不得改變。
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


def _flex_text(flex: dict) -> str:
    return "\n".join(_all_strings(flex))


def _section_titles(flex: dict) -> list[str]:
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
    return titles


def _not_found_pipeline_result_with_active_ingredients() -> dict:
    return {
        "combined_semantic_result": {
            "entities": {"ingredients": ["花青素"]},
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
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }


def test_not_found_active_ingredients_is_empty():
    """規則 1／4：查無產品時，active_ingredients 不得含使用者輸入的成分詞彙。"""
    report = generate_ingredient_report(_not_found_pipeline_result_with_active_ingredients())

    assert report["active_ingredients"] == []
    assert report["verified_ingredients"] == []


def test_not_found_moves_active_ingredients_into_user_mentioned_note():
    """規則 2／3：這些詞改放入 user_mentioned_ingredients，並顯示未驗證提示。"""
    report = generate_ingredient_report(_not_found_pipeline_result_with_active_ingredients())

    assert "花青素" in report["user_mentioned_ingredients"]
    assert report["user_mentioned_ingredients_note"] == "使用者提及成分：花青素（尚未經資料來源確認）"


def test_not_found_flex_does_not_show_active_ingredient_as_verified():
    """整體驗收：查無資料時不出現「主要成分：花青素」，只出現未驗證提示。"""
    report = generate_ingredient_report(_not_found_pipeline_result_with_active_ingredients())
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "主要成分：花青素" not in flex_text
    assert "主要成分" not in _section_titles(flex)
    assert "使用者提及成分：花青素（尚未經資料來源確認）" in flex_text


def test_confirmation_required_behavior_is_unchanged():
    """規則 5：confirmation_required 的行為不得改變（active_ingredients 本來就不會顯示）。"""
    pipeline_result = _not_found_pipeline_result_with_active_ingredients()
    pipeline_result["product_similar_candidates_stage"] = {
        "status": "found",
        "source": "tfda",
        "candidates": [
            {
                "name": "候選產品",
                "brand_or_applicant": "英屬皇家坎伯蘭",
                "source": "tfda",
                "stable_id": "tfda:test-001",
            }
        ],
    }

    report = generate_ingredient_report(pipeline_result)
    assert report["match_status"] == "confirmation_required"
    assert report["active_ingredients"] == []

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "找到可能相符的產品" in flex_text
    assert "主要成分：花青素" not in flex_text


def test_found_case_still_shows_active_ingredients_or_verified_ingredients():
    """規則 5：found 時仍正常顯示主要成分（沿用資料庫實際查到的成分列表）。

    EPA／DHA 屬於受控中英文對照表（ingredient_glossary.py）裡的
    role_type="active" 項目，因此會歸類到「主要營養／機能成分」區塊，
    而不是舊版統一的「成分列表」標題。
    """
    pipeline_result = {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {
                "product_name": "大研德國極品魚油軟膠囊",
                "brand_name": "大研生醫國際股份有限公司",
            },
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "found",
            "source": "tfda",
            "product": {
                "product_name": "大研德國極品魚油軟膠囊",
                "brand_name": "大研生醫國際股份有限公司",
                "ingredients": ["EPA", "DHA"],
            },
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda"],
        },
    }

    report = generate_ingredient_report(pipeline_result)
    assert report["verified_ingredients"] == ["EPA", "DHA"]
    assert report["ingredients"] == ["EPA", "DHA"]

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    titles = _section_titles(flex)
    assert "主要營養／機能成分" in titles
    assert "EPA" in flex_text and "DHA" in flex_text
