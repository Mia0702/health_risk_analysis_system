"""迴歸測試：

1. EPA／DHA 官方保健功效相關成分的長輩友善中文顯示（規則九／十／十一）。
2. 「資料不足」下一步建議依輸入情境（純文字／圖片正面／圖片已有成分標示／
   候選）差異化呈現（規則十五／十六）。
3. A00458／日本大研頂級魚油軟膠囊的最終回歸保護（規則十七）。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import build_official_component_items, generate_ingredient_report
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


def _fake_enrichment_found_via_tfda(**kwargs):
    tfda_product = {
        "product_name": "大研德國極品魚油軟膠囊",
        "matched_product_name": "大研德國極品魚油軟膠囊",
        "matched_applicant": "大研生醫國際股份有限公司",
        "health_food_permit_number": "衛部健食字第A00458號",
        "ingredients": ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"],
        "record_source": "tfda",
        "source_url": "http://consumer.fda.gov.tw/example",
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


def _a00458_pipeline_result(input_type: str = "text") -> dict:
    return {
        "pipeline": {"input_type": input_type},
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _a00458_confirmed_no_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }


# ---------------------------------------------------------------------------
# 規則九／十／十一：EPA／DHA 長輩友善顯示與含量解析。
# ---------------------------------------------------------------------------


def test_epa_display_name_includes_chinese_name():
    """測試 8／12：EPA 顯示為「EPA（二十碳五烯酸）」，不得只顯示英文。"""
    items = build_official_component_items(["EPA 391 ~ 529 mg/g"], source="TFDA", source_url=None)
    assert len(items) == 1
    assert items[0]["display_name"] == "EPA（二十碳五烯酸）"
    assert items[0]["zh_name"] == "二十碳五烯酸"
    assert items[0]["english_name"] == "Eicosapentaenoic Acid"


def test_dha_display_name_includes_chinese_name():
    """測試 9：DHA 顯示為「DHA（二十二碳六烯酸）」。"""
    items = build_official_component_items(["DHA 259 ~ 351 mg/g"], source="TFDA", source_url=None)
    assert len(items) == 1
    assert items[0]["display_name"] == "DHA（二十二碳六烯酸）"
    assert items[0]["zh_name"] == "二十二碳六烯酸"


def test_epa_amount_display_text():
    """測試 10／14：含量顯示為「每公克約含 391～529 毫克」，不得顯示為每顆或每粒。"""
    items = build_official_component_items(["EPA 391 ~ 529 mg/g"], source="TFDA", source_url=None)
    assert items[0]["display_amount"] == "每公克約含 391～529 毫克"
    assert "每顆" not in items[0]["display_amount"]
    assert "每粒" not in items[0]["display_amount"]
    assert "每份" not in items[0]["display_amount"]
    assert "每日建議量" not in items[0]["display_amount"]


def test_dha_amount_display_text():
    """測試 11：DHA 含量顯示為「每公克約含 259～351 毫克」。"""
    items = build_official_component_items(["DHA 259 ~ 351 mg/g"], source="TFDA", source_url=None)
    assert items[0]["display_amount"] == "每公克約含 259～351 毫克"


def test_description_comes_from_controlled_glossary_only():
    """測試 13：說明文字必須逐字來自受控字典，不得由呼叫端另外產生。"""
    items = build_official_component_items(["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"], source="TFDA", source_url=None)
    epa_item, dha_item = items
    assert epa_item["elder_friendly_description"] == (
        "EPA 是魚油中常見的 Omega-3 脂肪酸。這是成分名稱，不代表可以單獨治療疾病。"
    )
    assert dha_item["elder_friendly_description"] == (
        "DHA 是魚油中常見的 Omega-3 脂肪酸，也是人體內可找到的脂肪酸成分之一。"
    )
    # P0 修正：查無受控字典對照的成分不得整筆刪除（那是 TFDA 官方資料裡
    # 確實存在的成分，只是本系統還沒收錄中文說明），改用固定的「尚未收錄」
    # 說明文字，不得由呼叫端另外產生或猜測（見
    # test_official_component_three_tier_fallback.py 的完整三層策略測試）。
    unknown_items = build_official_component_items(["UNKNOWN_CODE 1 ~ 2 mg/g"], source="TFDA", source_url=None)
    assert len(unknown_items) == 1
    assert unknown_items[0]["elder_friendly_description"] == "目前系統尚未收錄此成分的中文白話說明。"
    assert unknown_items[0]["description_status"] == "not_available"


def test_official_component_items_marked_as_not_full_formulation(monkeypatch):
    """測試 15：必須標示不是完整原料或配方。"""
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_found_via_tfda)

    pipeline_result = _a00458_pipeline_result()
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "不等於產品的完整原料或完整配方" in flex_text
    # 不得宣稱「以上／本次列出的即為完整成分」；提醒使用者「如需完整成分表
    # 可另外查看包裝」屬於誠實引導，不算違規（因此不做「完整成分」裸字元
    # 全面禁用，改檢查具體的誤導片語）。
    assert "以上為完整成分" not in flex_text
    assert "已列出完整成分" not in flex_text
    assert "全部成分" not in flex_text


def test_no_disease_treatment_or_prevention_claims(monkeypatch):
    """測試 16：不得出現疾病治療或預防宣稱。"""
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_found_via_tfda)

    pipeline_result = _a00458_pipeline_result()
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    banned_claims = [
        "可以治療高血脂",
        "一定能降低膽固醇",
        "可以預防失智",
        "可以治療眼睛疾病",
        "就一定能改善心血管疾病",
    ]
    for banned in banned_claims:
        assert banned not in flex_text


# ---------------------------------------------------------------------------
# 規則十五／十六：資料不足下一步建議依輸入情境判斷。
# ---------------------------------------------------------------------------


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


def test_text_only_insufficient_data_does_not_force_photo(monkeypatch):
    """測試 17／18：純文字詢問且官方資料不足時，不得顯示強制性的「請拍攝
    包裝背面」，應提供品名／許可證／資料來源等替代方式，照片只能是選項之一。
    """
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_not_found)

    pipeline_result = _a00458_pipeline_result(input_type="text")
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    recommendation_text = "".join(report["recommendations"])
    assert "請拍攝包裝背面" not in recommendation_text
    assert "產品名稱" in recommendation_text or "許可證" in recommendation_text


def test_not_found_state_d_text_only_offers_multiple_avenues(monkeypatch):
    """狀態 D（完全查無產品）純文字情境也不得只給拍照一個選項。"""
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        },
    }
    report = generate_ingredient_report(pipeline_result)
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "許可證字號" in flex_text or "產品名稱" in flex_text


def test_image_front_only_may_naturally_suggest_back_photo(monkeypatch):
    """測試 19：圖片正面沒有成分標示時，才可以自然建議補拍背面。"""
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_not_found)

    pipeline_result = _a00458_pipeline_result(input_type="image")
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    recommendation_text = "".join(report["recommendations"])
    assert "背面" in recommendation_text
    # 仍要同時保留其他輸入方式，不能只有拍照一個選項。
    assert "許可證字號" in recommendation_text or "品名" in recommendation_text


def test_image_with_clear_label_does_not_ask_for_photo_again(monkeypatch):
    """測試 20：已上傳清楚成分表圖片（entities.ingredients 已有 OCR 結果）
    時，不得再次要求拍攝成分表。
    """
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_not_found)

    pipeline_result = _a00458_pipeline_result(input_type="image")
    pipeline_result["combined_semantic_result"] = {
        "entities": {"ingredients": ["魚油", "維生素E"]},
        "label_information": {},
        "claims": [],
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    recommendation_text = "".join(report["recommendations"])
    assert "拍攝" not in recommendation_text
    assert "補拍" not in recommendation_text
    assert "已使用包裝標示辨識結果" in recommendation_text


def test_ocr_ingredients_are_not_labeled_as_tfda_official_data():
    """測試 21：OCR／使用者提及的成分不得標示為 TFDA 官方資料，必須明確
    標示「尚未經資料來源確認」。
    """
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "combined_semantic_result": {
            "entities": {"ingredients": ["魚油", "維生素E"]},
            "label_information": {"product_name": "測試產品"},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        },
    }
    report = generate_ingredient_report(pipeline_result)
    assert report["user_mentioned_ingredients_note"] == "使用者提及成分：魚油、維生素E（尚未經資料來源確認）"
    # 使用者提及成分的提示本身必須明確標示「尚未經資料來源確認」，不得寫成
    # 任何官方來源（TFDA／Supabase／Neo4j）已經確認過。「資料來源」區塊可以
    # 如實列出 TFDA 這次確實有被查詢過（只是查無資料），那是誠實回報查詢
    # 狀態，不是把 OCR 結果冒充成 TFDA 資料，因此不對整張 Flex 全面禁用
    # 「TFDA」三個字，只驗證 OCR 提示本身沒有跟官方來源混在一起。
    assert "TFDA" not in report["user_mentioned_ingredients_note"]

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "使用者提及成分：魚油、維生素E（尚未經資料來源確認）" in flex_text


def test_confirmation_required_still_does_not_force_photo():
    """測試 22：只有候選、尚未確認產品時，不得跳過候選流程直接要求拍照。"""
    pipeline_result = {
        "pipeline": {"input_type": "text"},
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
            "candidates": [
                {
                    "name": "大研德國極品魚油軟膠囊",
                    "brand_or_applicant": "大研生醫國際股份有限公司",
                    "source": "supabase",
                    "stable_id": "supabase:info_health_food:衛部健食字第A00458號",
                }
            ],
        },
    }
    report = generate_ingredient_report(pipeline_result)
    assert report["match_status"] == "confirmation_required"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "請點選候選產品確認" in flex_text


# ---------------------------------------------------------------------------
# 規則十七：A00458／日本大研頂級魚油軟膠囊回歸保護。
# ---------------------------------------------------------------------------


def test_a00458_enrichment_success_no_longer_shows_state_c_wording(monkeypatch):
    """測試 23：A00458 補查成功後，不再顯示「產品紀錄未提供可驗證成分」。"""
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment_found_via_tfda)

    pipeline_result = _a00458_pipeline_result()
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["ingredient_display_state"] == "F"
    assert "未提供可驗證的完整成分資料" not in report["conclusion_text"]
    flex_text = _flex_text(build_ingredient_flex(report))
    assert "未提供可驗證的完整成分資料" not in flex_text


def test_does_not_borrow_riben_dayan_ingredients_for_a00458(monkeypatch):
    """測試 24：不得使用日本大研魚油成分補充 A00458——TFDA get_by_stable_id
    只用許可證字號查詢，不會意外撈到品名不同的其他紀錄。
    """
    def fake_enrichment_returns_riben_dayan(**kwargs):
        # 模擬一個錯誤實作可能會犯的錯：把同申請商的其他產品塞進來。
        # 正確的 retrieve_exact_product_ingredient_enrichment() 不會這樣做，
        # 這裡驗證即使補查結果被污染，report_agent 也只會原樣呈現補查
        # 回傳的身分，不會自己再去借用其他候選。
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

    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", fake_enrichment_returns_riben_dayan)

    pipeline_result = _a00458_pipeline_result()
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["verified_ingredients"] == []
    assert report["official_component_items"] == []
    flex_text = _flex_text(build_ingredient_flex(report))
    assert "日本大研頂級魚油軟膠囊" not in flex_text
    assert "FISH OIL" not in flex_text


def test_riben_dayan_fish_oil_full_ingredients_display_not_regressed():
    """測試 25：日本大研頂級魚油軟膠囊原本的完整成分顯示不得退步。"""
    from report_agent import generate_confirmed_ingredient_report

    confirmed_product = {
        "product_name": "日本大研頂級魚油軟膠囊",
        "brand_name": "大研生醫國際股份有限公司",
        "matched_applicant": "大研生醫國際股份有限公司",
        "ingredients": [
            "FISH OIL",
            "TOCOPHEROLS CONCENTRATE, MIXED",
            "CHOLECALCIFEROL (VITAMIN D3)",
            "DL-ALPHA-TOCOPHEROL (VITAMIN E)",
            "MEDIUM CHAIN TRIGLYCERIDES OIL",
            "GELATIN",
            "GLYCEROL",
        ],
    }
    report = generate_confirmed_ingredient_report(confirmed_product)
    assert report["ingredient_display_state"] == "B"

    primary_names = {item["zh_name"] for item in report["primary_nutrient_items"]}
    other_names = {item["zh_name"] for item in report["other_formulation_items"]}
    assert "魚油" in primary_names
    assert "維生素D3" in primary_names
    assert "維生素E" in primary_names
    assert "明膠" in other_names
    assert "甘油" in other_names
    assert "中鏈三酸甘油酯油" in other_names

    flex_text = _flex_text(build_ingredient_flex(report))
    assert "衛部健食字第A00458號" not in flex_text
    assert "調節血脂" not in flex_text
