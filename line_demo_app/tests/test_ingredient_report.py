"""迴歸測試：ingredient_query 不可以把「使用者提及的成分」顯示成「已驗證成分」。

失敗案例：使用者問「大研生醫德國頂級魚油有哪些成分」，Supabase、Neo4j、TFDA
三個來源皆查無這項產品時，原本的 generate_ingredient_report() 會 fallback 使用
entities.ingredients（AI 從使用者輸入萃取出來的「魚油」），把它塞進 ingredients
欄位，顯示在「成分列表」區塊，看起來就像是查證過的產品成分，但實際上只是
使用者自己說的話，資料庫完全沒有驗證過。

規則：
- 區分 user_mentioned_ingredients（使用者輸入萃取，未驗證）與
  verified_ingredients（只能來自 product_retrieval_stage 實際查到的產品資料）。
- 查無資料時，「成分列表」（ingredients／verified_ingredients）不可以出現
  使用者輸入的詞彙，改用「使用者提及成分：魚油（尚未經資料來源確認）」呈現。
- 兩者不可以混用：即使使用者提到的成分剛好跟資料庫查到的成分不同，也不可以
  把使用者提到的詞彙加進 verified_ingredients。
"""

from line_demo_app.report_agent import generate_ingredient_report
from line_demo_app.templates import build_ingredient_flex


def _pipeline_result(product_stage: dict, entities_ingredients: list[str]) -> dict:
    return {
        "combined_semantic_result": {
            "entities": {"ingredients": entities_ingredients},
            "label_information": {
                "product_name": "德國頂級魚油",
                "brand_name": "大研生醫",
            },
            "claims": [],
        },
        "product_retrieval_stage": product_stage,
    }


def test_retrieval_not_found_verified_ingredients_is_empty_and_does_not_leak_user_input():
    """驗收：retrieval 查無 → verified_ingredients 為空，成分列表不可出現使用者輸入的詞彙。"""
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
        entities_ingredients=["魚油"],
    )

    report = generate_ingredient_report(pipeline_result)

    assert report["verified_ingredients"] == []
    # 「成分列表」既有的「查無資料時顯示提示文字」慣例維持不變，只是來源不再
    # fallback 到使用者輸入，而是變成真正的空清單再套用提示文字（文字內容見
    # test_ingredient_report_no_result_display.py 的規則 4）。
    assert report["ingredients"] == ["目前未取得可驗證的成分資料。"]
    assert "魚油" not in report["ingredients"]
    assert "魚油" not in report["verified_ingredients"]


def test_retrieval_not_found_shows_user_mentioned_ingredients_note():
    """驗收：使用者提及成分要能被看見，但明確標示尚未經資料來源確認（規則 5）。"""
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)"],
        },
        entities_ingredients=["魚油"],
    )

    report = generate_ingredient_report(pipeline_result)

    assert report["user_mentioned_ingredients"] == ["魚油"]
    assert report["user_mentioned_ingredients_note"] == "使用者提及成分：魚油（尚未經資料來源確認）"


def test_retrieval_found_shows_verified_ingredients():
    """驗收：retrieval 查到產品成分 → 顯示已驗證成分。"""
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "大研德國極品魚油軟膠囊",
                "brand_name": "大研生醫國際股份有限公司",
                "ingredients": ["魚油", "維生素E"],
            },
            "attempted_sources": ["supabase"],
        },
        entities_ingredients=["魚油"],
    )

    report = generate_ingredient_report(pipeline_result)

    assert report["verified_ingredients"] == ["魚油", "維生素E"]
    assert report["ingredients"] == ["魚油", "維生素E"]
    # 已經有驗證過的成分資料時，不需要再顯示「尚未經資料來源確認」的提示。
    assert report["user_mentioned_ingredients_note"] is None


def test_user_mentioned_and_verified_ingredients_are_not_mixed():
    """驗收：使用者提及與資料庫成分不得混用，即使兩者不同也不可以合併顯示成驗證過的成分。"""
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "found",
            "source": "tfda",
            "product": {
                "product_name": "大研德國極品魚油軟膠囊",
                "brand_name": "大研生醫國際股份有限公司",
                "ingredients": ["維生素E"],
            },
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda"],
        },
        entities_ingredients=["魚油"],
    )

    report = generate_ingredient_report(pipeline_result)

    assert report["verified_ingredients"] == ["維生素E"]
    assert "魚油" not in report["verified_ingredients"]
    assert report["ingredients"] == ["維生素E"]
    assert "魚油" not in report["ingredients"]
    assert report["user_mentioned_ingredients"] == ["魚油"]


def test_flex_does_not_leak_user_mentioned_ingredient_into_ingredient_list_when_not_found():
    """驗收：retrieval 為 not_found 時（狀態 D，即使 AI 從使用者句子抽出品牌或
    產品名稱也仍屬於狀態 D），狀態 D 卡片不再顯示「成分列表」區塊（規則見
    test_ingredient_state_d_and_duplicate_candidates.py 與本次任務指示第三節），
    「魚油」只能出現在獨立、明確標示「尚未經資料來源確認」的提示裡。
    """
    pipeline_result = _pipeline_result(
        product_stage={
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)"],
        },
        entities_ingredients=["魚油"],
    )

    report = generate_ingredient_report(pipeline_result)
    assert report["conclusion_text"] == "目前查不到這項產品的可驗證成分資料。"
    flex = build_ingredient_flex(report)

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

    flex_text = "\n".join(_all_strings(flex))

    # 狀態 D 不再有「成分列表」區塊，「魚油」只能以「使用者提及成分」這個
    # 明確標示尚未驗證的提示形式出現（product_name 本身也含「魚油」二字，
    # 屬於「您輸入的產品名稱」，不算成分列表洩漏，因此不對出現次數計數，
    # 只驗證不存在「成分列表」區塊，以及提示文字確實存在）。
    assert "成分列表" not in flex_text
    assert "使用者提及成分：魚油（尚未經資料來源確認）" in flex_text
