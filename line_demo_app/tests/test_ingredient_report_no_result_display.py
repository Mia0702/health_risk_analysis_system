"""迴歸測試：ingredient_query 在無精確結果、也無候選產品時的 Flex 顯示。

失敗案例：使用者問「大研生醫德國頂級魚油有哪些成分」，Supabase、Neo4j、TFDA
三個來源皆查無資料，也沒有找到同品牌近似候選時，語意萃取有時會把使用者自己
的提問（例如「詢問德國頂級魚油有哪些成分」）誤判成一筆宣稱，claimed_effect
變成「成分詢問」這種描述使用者意圖的文字，被當成產品的「功效宣稱」顯示出來
（例如「功效：成分詢問」），但這根本不是產品真正的功效宣稱。

規則：
1. user_intent 或「成分資訊詢問」不得出現在功效欄位。
2. verified_claims（過濾使用者意圖後的功效宣稱）為空時，隱藏「宣稱功效」區塊。
3. 已驗證使用方式為空時，隱藏「使用方式」區塊。
4. verified_ingredients 為空時，只顯示一次：「目前未取得可驗證的成分資料。」
5. 沒有主要成分、警語資料時，隱藏對應區塊，不顯示預設空值文字。
6. confirmation_required 的候選卡行為維持不變。
7. found 時維持顯示資料庫實際成分。
"""

from line_demo_app.report_agent import generate_ingredient_report
from line_demo_app.templates import build_ingredient_flex

NO_VERIFIED_INGREDIENTS_MESSAGE = "目前未取得可驗證的成分資料。"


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


def _no_result_no_candidate_pipeline_result(
    claim_category: str = "unknown",
    claimed_effect: str = "成分詢問",
    claim_text: str = "詢問德國頂級魚油有哪些成分",
    label_information: dict | None = None,
) -> dict:
    return {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": label_information or {
                "product_name": "德國頂級魚油",
                "brand_name": "大研生醫",
            },
            "claims": [
                {
                    "claim_category": claim_category,
                    "claimed_effect": claimed_effect,
                    "claim_text": claim_text,
                    "certainty_level": "unclear",
                    "possible_red_flags": ["none"],
                }
            ],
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


def test_user_intent_claim_is_filtered_out_of_claimed_effects():
    """規則 1：user_intent 或「成分資訊詢問」不得出現在功效欄位。"""
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())

    assert report["claimed_effects"] == []
    assert "成分詢問" not in report["claimed_effects"]
    assert not any("詢問" in effect for effect in report["claimed_effects"])


def test_no_result_no_candidate_flex_does_not_show_intent_as_effect():
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "成分詢問" not in flex_text
    assert "功效：成分詢問" not in flex_text
    assert "user_intent" not in flex_text


def test_empty_claimed_effects_hides_effect_section():
    """規則 2：verified_claims 為空時，隱藏「宣稱功效」區塊。"""
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())
    assert report["claimed_effects"] == []

    flex = build_ingredient_flex(report)
    assert "宣稱功效" not in _section_titles(flex)


def test_empty_usage_hides_usage_section():
    """規則 3：已驗證使用方式為空時，隱藏「使用方式」區塊。

    「使用方式」區塊是獨立的醒目提示框（label 文字非 bold，不算在
    _section_titles 收集範圍內），所以直接檢查 body_contents 裡有沒有任何
    box 的第一個文字節點是「使用方式」這個 label，而不是整段文字比對
    （通用建議文案裡本來就會出現「使用方式」這個詞，不算違反規則）。
    """
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())
    assert not report.get("usage")

    flex = build_ingredient_flex(report)

    def _has_usage_label_box(node):
        if isinstance(node, dict):
            if node.get("type") == "box" and isinstance(node.get("contents"), list) and node["contents"]:
                first = node["contents"][0]
                if isinstance(first, dict) and first.get("text") == "使用方式":
                    return True
            return any(_has_usage_label_box(value) for value in node.values())
        if isinstance(node, list):
            return any(_has_usage_label_box(item) for item in node)
        return False

    assert not _has_usage_label_box(flex.get("body", {}))


def test_empty_verified_ingredients_shows_message_exactly_once():
    """規則 4：verified_ingredients 為空時，report 資料欄位仍保留固定訊息一次
    （供其他呼叫端使用），但狀態 D 卡片本身不再顯示「成分列表」區塊，因此
    這則訊息不會出現在 Flex 畫面上（見本次任務指示第三節：D 狀態必須隱藏
    成分列表）。
    """
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())
    assert report["verified_ingredients"] == []
    assert report["ingredients"] == [NO_VERIFIED_INGREDIENTS_MESSAGE]

    flex = build_ingredient_flex(report)
    flex_text_nodes = _all_strings(flex)
    occurrences = sum(1 for text in flex_text_nodes if NO_VERIFIED_INGREDIENTS_MESSAGE in text)
    assert occurrences == 0


def test_empty_active_ingredients_and_warnings_hide_sections_without_placeholder():
    """規則 5：沒有主要成分、警語資料時，隱藏對應區塊，不顯示預設空值文字。"""
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())
    assert report["active_ingredients"] == []
    assert report["warnings"] == []

    flex = build_ingredient_flex(report)
    titles = _section_titles(flex)
    flex_text = _flex_text(flex)

    assert "主要成分" not in titles
    assert "警語" not in titles
    assert "未特別標示主要成分" not in flex_text
    assert "未提供警語資訊" not in flex_text


def test_no_result_no_candidate_only_shows_ingredient_list_section():
    """整體驗收：無結果、無候選時（狀態 D），結論橫幅「目前查不到這項產品的
    可驗證成分資料。」只出現一次，卡片只保留查詢結果／您輸入的產品名稱／
    建議下一步／資料來源（本案例無使用者提及成分），不出現「成分列表」／
    「AI 分析摘要」／「本次重點」／宣稱功效／使用方式／主要成分／警語等
    區塊（本次任務指示第三節：D 狀態必須簡化為固定五個區塊）。
    """
    report = generate_ingredient_report(_no_result_no_candidate_pipeline_result())
    assert report["conclusion_text"] == "目前查不到這項產品的可驗證成分資料。"

    flex = build_ingredient_flex(report)
    titles = _section_titles(flex)
    flex_text_nodes = _all_strings(flex)
    flex_text = "\n".join(flex_text_nodes)
    occurrences = sum(1 for text in flex_text_nodes if report["conclusion_text"] in text)

    assert occurrences == 1
    assert "成分列表" not in titles
    assert "AI 分析摘要" not in flex_text
    assert "本次重點" not in flex_text
    assert "主要營養／機能成分" not in titles
    assert "宣稱功效" not in titles
    assert "主要成分" not in titles
    assert "警語" not in titles


def test_confirmation_required_behavior_is_unchanged():
    """規則 6：confirmation_required 的候選卡行為維持不變。"""
    pipeline_result = _no_result_no_candidate_pipeline_result()
    pipeline_result["product_similar_candidates_stage"] = {
        "status": "found",
        "source": "tfda",
        "candidates": [
            {
                "name": "大研德國極品魚油軟膠囊",
                "brand_or_applicant": "大研生醫國際股份有限公司",
                "source": "tfda",
                "stable_id": "tfda:衛部健食字第A00458號",
            }
        ],
    }

    report = generate_ingredient_report(pipeline_result)
    assert report["match_status"] == "confirmation_required"
    assert report["verified_ingredients"] == []

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "找到可能相符的產品" in flex_text
    assert "請確認完整品名或提供包裝照片" in flex_text
    # confirmation_required 卡片本來就不顯示成分／功效／使用方式相關區塊。
    assert "成分列表" not in _section_titles(flex)


def test_found_case_still_shows_verified_ingredients_effects_and_usage():
    """規則 7：found 時維持顯示資料庫實際成分（以及仍然有效的功效／使用方式資訊）。"""
    pipeline_result = {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {
                "product_name": "大研德國極品魚油軟膠囊",
                "brand_name": "大研生醫國際股份有限公司",
                "usage": "每日2粒，飯後食用。",
            },
            "claims": [
                {
                    "claim_category": "health_benefit",
                    "claimed_effect": "有助於降低血中三酸甘油酯",
                    "claim_text": "本產品有助於降低血中三酸甘油酯。",
                    "certainty_level": "moderate",
                    "possible_red_flags": ["none"],
                }
            ],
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
    assert report["claimed_effects"] == ["有助於降低血中三酸甘油酯"]
    assert report["usage"] == "每日2粒，飯後食用。"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    titles = _section_titles(flex)

    assert "主要營養／機能成分" in titles
    assert "EPA" in flex_text and "DHA" in flex_text
    assert "宣稱功效" in titles
    assert "有助於降低血中三酸甘油酯" in flex_text
    assert "使用方式" in flex_text
    assert "每日2粒，飯後食用。" in flex_text
