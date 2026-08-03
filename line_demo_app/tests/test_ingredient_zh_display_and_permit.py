"""迴歸測試：ingredient_query、產品候選卡、registration_query 的顯示內容修正。

規則（節錄自本次任務指示）：
1. 英文成分必須顯示中文名稱，英文原文放在次要位置，不得只顯示未翻譯的
   全大寫英文原料。
2. 主要營養／機能成分（active／nutrient）與其他配方成分（other，例如澱粉、
   卡拉膠、甘油）必須分區顯示，不得混在一起當成「主要成分」。
3. approved_health_claims 只能來自精確產品的官方核准功效類別，不得把
   ingredients 複製進去。
4. approved_health_claims 為空時，不得顯示舊版「已整理出成分與功效」文字。
5. 精確查到健康食品時，正確顯示「衛部健食字……號」格式的許可證字號。
6. Supabase 一般登錄號、資料表流水號不得冒充健康食品許可證。
7. 候選去重：相同品名＋申請商（或相同許可證字號）不得重複顯示。
8. 查無產品時，使用者輸入的產品名稱必須標為「您輸入的產品名稱」，不得呈現
   為官方已驗證產品。
9. 查無健康食品許可證時，不得判定產品違法。
"""

from line_demo_app.report_agent import generate_ingredient_report, generate_registration_report
from line_demo_app.templates import build_ingredient_flex, build_registration_flex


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


def _visible_text(flex: dict) -> str:
    """只收集實際會顯示給使用者看的文字節點（type == "text" 的 text 欄位），
    不包含 postback 的 data／displayText 這類非可視欄位（例如 stable_id
    本來就會出現在 postback data 裡，但那不是「顯示給使用者看」）。
    """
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


import re

# 與 report_agent.py／三個 adapter 一致的健康食品許可證格式驗證（本檔案只用來
# 模擬 adapter 已經標準化好的 found_product 欄位，不重新實作完整清理邏輯）。
_TEST_HEALTH_FOOD_PERMIT_PATTERN = re.compile(r"^(衛部|衛署)健食(?:規)?字第[A-Za-z0-9\-]+號$")


def _simulate_health_food_permit_number(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", "", value.strip())
    return text if _TEST_HEALTH_FOOD_PERMIT_PATTERN.match(text) else None


def _found_pipeline_result(ingredients: list[str], category: str | None = None, license_no=None) -> dict:
    # 模擬 adapter 已經標準化好的欄位（report_agent.py 現在直接讀取
    # approved_health_claim_categories／approved_health_claim_text／
    # health_food_permit_number，不再自行從 category／license_no 推導）。
    # 本測試檔案只用單一、已經乾淨的功效類別字串，不需要重現 Supabase 的
    # 複合字串清理邏輯，那部分由 knowledge_retrieval 自己的測試覆蓋。
    product = {
        "product_name": "測試魚油軟膠囊",
        "brand_name": "測試生技股份有限公司",
        "ingredients": ingredients,
        "approved_health_claim_categories": [category] if category else [],
        "approved_health_claim_text": "",
        "health_food_permit_number": _simulate_health_food_permit_number(license_no),
    }
    if category is not None:
        product["category"] = category
    if license_no is not None:
        product["license_no"] = license_no
    return {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": product,
            "attempted_sources": ["supabase"],
        },
    }


# ---------------------------------------------------------------------------
# 規則 1／2：中文名稱在前、英文原文在後；主要營養機能成分與其他配方成分分區。
# ---------------------------------------------------------------------------


def test_english_ingredient_shows_chinese_name_with_english_as_secondary():
    report = generate_ingredient_report(
        _found_pipeline_result(["FISH OIL"], category="調節血脂", license_no="衛部健食字第A00458號")
    )
    items = report["ingredient_items"]
    fish_oil_item = next(item for item in items if item["raw_name"] == "FISH OIL")
    assert fish_oil_item["zh_name"] == "魚油"
    assert fish_oil_item["role_type"] == "active"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    # 中文名稱要先出現，且同一行內英文原文放在中文名稱之後（次要位置）。
    assert "魚油（FISH OIL）" in flex_text


def test_main_ingredients_and_excipients_are_shown_in_separate_sections():
    report = generate_ingredient_report(
        _found_pipeline_result(
            ["FISH OIL", "CHOLECALCIFEROL (VITAMIN D3)", "CORN STARCH", "CARRAGEENAN", "GLYCEROL"]
        )
    )
    primary_names = {item["raw_name"] for item in report["primary_nutrient_items"]}
    other_names = {item["raw_name"] for item in report["other_formulation_items"]}

    assert primary_names == {"FISH OIL", "CHOLECALCIFEROL (VITAMIN D3)"}
    assert other_names == {"CORN STARCH", "CARRAGEENAN", "GLYCEROL"}
    # 規則：不要將澱粉、卡拉膠、甘油等直接列為主要機能成分。
    assert "CORN STARCH" not in primary_names
    assert "CARRAGEENAN" not in primary_names
    assert "GLYCEROL" not in primary_names

    flex = build_ingredient_flex(report)
    titles = _section_titles(flex)
    flex_text = _flex_text(flex)

    assert "主要營養／機能成分" in titles
    assert "其他配方成分" in titles
    assert "魚油" in flex_text and "維生素D3" in flex_text
    assert "玉米澱粉" in flex_text and "卡拉膠" in flex_text and "甘油" in flex_text


def test_unknown_ingredient_shows_raw_name_with_unconfirmed_marker_not_guessed():
    report = generate_ingredient_report(_found_pipeline_result(["SOME UNKNOWN RAW MATERIAL XYZ"]))
    item = report["unclassified_ingredient_items"][0]
    assert item["zh_name"] is None
    assert item["role_type"] == "unknown"
    assert item["plain_description"] == ""

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "SOME UNKNOWN RAW MATERIAL XYZ（中文名稱待確認）" in flex_text


# ---------------------------------------------------------------------------
# 規則 3／4：官方核准保健功效與成分不得混用；沒有官方功效時不得誤導文字。
# ---------------------------------------------------------------------------


def test_approved_health_claims_does_not_include_ingredient_names():
    report = generate_ingredient_report(_found_pipeline_result(["FISH OIL", "GLYCEROL"], category="調節血脂"))
    assert report["approved_health_claim_categories"] == ["調節血脂"]
    assert "FISH OIL" not in report["approved_health_claim_categories"]
    assert "GLYCEROL" not in report["approved_health_claim_categories"]
    assert "魚油" not in report["approved_health_claim_categories"]


def test_empty_approved_health_claims_does_not_show_old_summary_text():
    report = generate_ingredient_report(_found_pipeline_result(["FISH OIL"]))  # 無 category
    assert report["approved_health_claim_categories"] == []
    assert report["conclusion_text"] == "已找到產品成分資料；目前未取得官方核准保健功效資料。"
    assert report["conclusion_text"] != "已為您整理出成分與功效資訊。"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "已整理出成分與功效" not in flex_text
    assert "官方核准保健功效" not in _section_titles(flex)


def test_has_ingredients_and_approved_claims_shows_state_a_text():
    report = generate_ingredient_report(_found_pipeline_result(["FISH OIL"], category="調節血脂"))
    assert report["conclusion_text"] == "已為您整理出產品成分與官方核准保健功效。"

    flex = build_ingredient_flex(report)
    titles = _section_titles(flex)
    flex_text = _flex_text(flex)
    assert "官方核准保健功效類別" in titles
    assert "調節血脂" in flex_text


# ---------------------------------------------------------------------------
# 規則 5／6：健康食品許可證字號格式驗證。
# ---------------------------------------------------------------------------


def test_valid_health_food_permit_number_is_shown():
    report = generate_ingredient_report(
        _found_pipeline_result(["FISH OIL"], license_no="衛部健食字第A00458號")
    )
    assert report["health_food_permit_number"] == "衛部健食字第A00458號"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "健康食品許可證：衛部健食字第A00458號" in flex_text


def test_general_registration_number_is_not_shown_as_health_food_permit():
    """規則 6：Supabase 一般登錄號、資料表流水號不得冒充健康食品許可證。"""
    report = generate_ingredient_report(_found_pipeline_result(["FISH OIL"], license_no=1139089269))
    assert report["health_food_permit_number"] is None

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "1139089269" not in flex_text
    assert "健康食品許可證：未查到" in flex_text


def test_registration_query_general_registration_number_not_shown_as_permit():
    pipeline_result = {
        "original_input": {"text": ""},
        "pipeline": {"input_type": "text"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "測試一般食品",
                "brand_name": "測試公司",
                "license_no": 1139089269,
            },
            "attempted_sources": ["supabase"],
        },
    }
    report = generate_registration_report(pipeline_result)
    assert report["health_food_permit_number"] is None

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "1139089269" not in flex_text
    assert "健康食品許可證：未查到" in flex_text


# ---------------------------------------------------------------------------
# 規則 7：候選去重。
# ---------------------------------------------------------------------------


def _not_found_pipeline_with_candidates(candidates: list[dict]) -> dict:
    return {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {"product_name": "測試魚油", "brand_name": "測試品牌"},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)"],
        },
        "product_similar_candidates_stage": {"status": "found", "source": "supabase", "candidates": candidates},
    }


def test_duplicate_candidates_with_same_name_and_applicant_are_deduped():
    candidates = [
        {
            "name": "測試魚油軟膠囊",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_23:1001",
        },
        {
            "name": "測試魚油軟膠囊",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_24:2002",
        },
        {
            "name": "測試魚油軟膠囊 B 款",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_23:3003",
        },
    ]
    report = generate_ingredient_report(_not_found_pipeline_with_candidates(candidates))
    assert len(report["candidate_products"]) == 2
    kept_stable_ids = [c["stable_id"] for c in report["candidate_products"]]
    assert "supabase:food_registration_records_23:1001" in kept_stable_ids
    assert "supabase:food_registration_records_24:2002" not in kept_stable_ids
    assert "supabase:food_registration_records_23:3003" in kept_stable_ids


def test_duplicate_candidates_with_same_permit_number_are_deduped():
    """兩筆候選其他排序條件（許可證、相似度、品牌、完整度）都相同時，最後的
    來源優先序（TFDA > Supabase > Neo4j）決定保留哪一筆；這裡刻意用 TFDA
    候選驗證它會勝出。
    """
    candidates = [
        {
            "name": "測試健康食品甲",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
        {
            "name": "測試健康食品甲",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "tfda",
            "stable_id": "tfda:衛部健食字第A00458號",
        },
    ]
    report = generate_ingredient_report(_not_found_pipeline_with_candidates(candidates))
    assert len(report["candidate_products"]) == 1
    assert report["candidate_products"][0]["stable_id"] == "tfda:衛部健食字第A00458號"


def test_candidate_confirmation_flex_shows_permit_number_without_leaking_to_other_candidate():
    candidates = [
        {
            "name": "測試健康食品甲",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
        },
        {
            "name": "測試一般食品乙",
            "brand_or_applicant": "測試生技股份有限公司",
            "source": "supabase",
            "stable_id": "supabase:food_registration_records_23:9999",
        },
    ]
    report = generate_ingredient_report(_not_found_pipeline_with_candidates(candidates))
    assert report["match_status"] == "confirmation_required"
    permit_numbers = {c["stable_id"]: c["health_food_permit_number"] for c in report["candidate_products"]}
    assert permit_numbers["supabase:info_health_food:衛部健食字第A00458號"] == "衛部健食字第A00458號"
    assert permit_numbers["supabase:food_registration_records_23:9999"] is None

    flex = build_ingredient_flex(report)
    visible_text = _visible_text(flex)
    assert "健康食品許可證：衛部健食字第A00458號" in visible_text
    # 「9999」是候選乙的 stable_id 片段，只能出現在 postback data 裡供精確
    # 取回產品用，不可以顯示成候選乙的健康食品許可證（規則 IV.7：不得將不同
    # 候選產品的字號套用到目前產品）。
    assert "9999" not in visible_text


# ---------------------------------------------------------------------------
# 規則 8：查無產品時，使用者輸入名稱不得標為官方確認產品。
# ---------------------------------------------------------------------------


def test_not_found_product_name_is_labeled_as_user_input_not_verified_product():
    pipeline_result = {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {"product_name": "使用者輸入的產品", "brand_name": "使用者輸入的品牌"},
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
    report = generate_ingredient_report(pipeline_result)
    assert report["product_retrieval_status"] != "found"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "您輸入的產品名稱" in flex_text
    # 「產品」單獨作為標籤（官方已驗證用語）不可以出現在查無資料的情境。
    labels = [
        node.get("text")
        for node in _walk_all_text_nodes(flex)
        if node.get("size") == "xs" and node.get("color") == "#5F6368"
    ]
    assert "產品" not in labels


def _walk_all_text_nodes(value):
    nodes = []
    if isinstance(value, dict):
        if value.get("type") == "text":
            nodes.append(value)
        for v in value.values():
            nodes.extend(_walk_all_text_nodes(v))
    elif isinstance(value, list):
        for item in value:
            nodes.extend(_walk_all_text_nodes(item))
    return nodes


def test_found_product_name_is_labeled_as_product_not_user_input():
    report = generate_ingredient_report(_found_pipeline_result(["FISH OIL"]))
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "您輸入的產品名稱" not in flex_text


# ---------------------------------------------------------------------------
# 規則 9：「雙鶴極品靈芝」查無許可證時，不得判定產品違法。
# ---------------------------------------------------------------------------


def test_shuang_he_lingzhi_not_found_does_not_assert_illegality():
    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "pipeline": {"input_type": "text"},
        "combined_semantic_result": {
            "entities": {},
            "label_information": {"product_name": "雙鶴極品靈芝", "brand_name": "雙鶴"},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": "雙鶴", "product_name": "雙鶴極品靈芝"},
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }
    report = generate_registration_report(pipeline_result)
    assert "產品不合法" not in report["conclusion_text"]
    assert "已違法" not in report["conclusion_text"]
    assert "不等於產品違法" in report["conclusion_text"]
    assert "也可能屬於一般食品" in report["conclusion_text"]

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "產品不合法" not in flex_text
    titles = _section_titles(flex)
    assert titles == ["查詢結果", "查詢範圍", "建議下一步", "資料來源"]
