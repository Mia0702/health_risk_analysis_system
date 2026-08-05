"""迴歸測試：官方成分（TFDA「保健功效相關成分」）三層顯示策略，修正 P0
問題——build_official_component_items() 過去會在 glossary 查無對照、含量
格式無法解析、單位不認識時整筆略過該官方成分，導致 TFDA 官方資料明明有
成分，系統卻又回覆「沒有可確認成分」。

核心規則：只要 TFDA 精確命中的同一產品紀錄中，「保健功效相關成分」存在
非空內容，就必須保留並顯示；glossary 只能提供額外的中文名稱／英文全名／
長輩友善說明，不能決定該官方成分是否存在。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import build_official_component_items, generate_ingredient_report


UNKNOWN_DESCRIPTION = "目前系統尚未收錄此成分的中文白話說明。"


# ---------------------------------------------------------------------------
# 測試 1／2：已知 glossary（EPA），可解析／無法解析含量。
# ---------------------------------------------------------------------------


def test_known_glossary_with_parsable_amount_uses_elder_friendly_format():
    """測試 1：已知 glossary＋可解析含量，使用長輩友善名稱與含量。"""
    items = build_official_component_items(["EPA 391 ~ 529 mg/g"], source="TFDA", source_url=None)
    assert len(items) == 1
    item = items[0]
    assert item["display_name"] == "EPA（二十碳五烯酸）"
    assert item["display_amount"] == "每公克約含 391～529 毫克"
    assert item["amount_parse_status"] == "parsed"
    assert item["description_status"] == "controlled_glossary"
    assert item["raw_component_text"] == "EPA 391 ~ 529 mg/g"
    assert item["raw_component_name"] == "EPA"


def test_known_glossary_with_unparsable_amount_keeps_raw_official_content():
    """測試 2：已知 glossary＋無法解析含量，仍顯示官方原始內容，不得丟棄
    也不得自行換算。
    """
    items = build_official_component_items(["EPA 不少於 391 mg/g"], source="TFDA", source_url=None)
    assert len(items) == 1
    item = items[0]
    assert item["display_name"] == "EPA（二十碳五烯酸）"
    assert item["display_amount"] == "官方資料：EPA 不少於 391 mg/g"
    assert item["amount_parse_status"] == "raw_fallback"
    assert item["raw_amount_text"] is None
    assert item["raw_component_text"] == "EPA 不少於 391 mg/g"
    assert item["description_status"] == "controlled_glossary"
    assert item["elder_friendly_description"] == (
        "EPA 是魚油中常見的 Omega-3 脂肪酸。這是成分名稱，不代表可以單獨治療疾病。"
    )


# ---------------------------------------------------------------------------
# 測試 3／4／5：未知 glossary，可解析／無法解析含量。
# ---------------------------------------------------------------------------


def test_unknown_glossary_with_parsable_amount_is_not_discarded():
    """測試 3：未知 glossary＋可解析含量，保留官方成分，不得刪除。"""
    items = build_official_component_items(["XYZ 10 ~ 20 mg/g"], source="TFDA", source_url=None)
    assert len(items) == 1
    item = items[0]
    assert item["code"] == "XYZ"
    assert item["description_status"] == "not_available"
    # 未知成分仍必須保留可解析出來的含量資訊。
    assert item["amount_parse_status"] == "parsed"
    assert item["display_amount"] == "每公克約含 10～20 毫克"


def test_unknown_glossary_with_unparsable_amount_keeps_full_raw_text():
    """測試 4：未知 glossary＋無法解析含量，保留完整官方原始文字。"""
    items = build_official_component_items(["未知官方成分 X 20 mg"], source="TFDA", source_url=None)
    assert len(items) == 1
    item = items[0]
    assert item["raw_component_text"] == "未知官方成分 X 20 mg"
    assert item["display_amount"] == "官方資料：未知官方成分 X 20 mg"
    assert item["display_name"] == "未知官方成分 X"
    assert item["amount_parse_status"] == "raw_fallback"


def test_unknown_glossary_shows_fixed_not_available_description():
    """測試 5：未知 glossary 顯示固定文字「目前系統尚未收錄此成分的中文白話說明。」"""
    items = build_official_component_items(["未知官方成分 X 20 mg"], source="TFDA", source_url=None)
    assert items[0]["elder_friendly_description"] == UNKNOWN_DESCRIPTION
    assert items[0]["description_status"] == "not_available"


# ---------------------------------------------------------------------------
# 測試 6／7：混合資料時不得只留下部分項目。
# ---------------------------------------------------------------------------


def test_mixed_known_and_unknown_components_all_shown():
    """測試 6：EPA、DHA 與一筆未知成分都必須顯示。"""
    items = build_official_component_items(
        ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g", "未知官方成分 X 20 mg"],
        source="TFDA",
        source_url=None,
    )
    assert len(items) == 3
    display_names = [item["display_name"] for item in items]
    assert display_names == ["EPA（二十碳五烯酸）", "DHA（二十二碳六烯酸）", "未知官方成分 X"]


def test_one_parsable_one_unparsable_both_kept():
    """測試 7：一筆可解析、一筆不可解析時，不得只留下可解析項目。"""
    items = build_official_component_items(
        ["EPA 391 ~ 529 mg/g", "DHA 不少於 259 mg/g"], source="TFDA", source_url=None
    )
    assert len(items) == 2
    assert items[0]["amount_parse_status"] == "parsed"
    assert items[1]["amount_parse_status"] == "raw_fallback"
    assert items[1]["display_amount"] == "官方資料：DHA 不少於 259 mg/g"


# ---------------------------------------------------------------------------
# 測試 8／9：狀態 F 判定只依 official_component_items 是否非空。
# ---------------------------------------------------------------------------


def _confirmed_no_local_ingredients_product() -> dict:
    return {
        "product_name": "測試魚油軟膠囊",
        "brand_name": None,
        "matched_applicant": "測試生技股份有限公司",
        "matched_product_name": "測試魚油軟膠囊",
        "ingredients": [],
        "health_food_permit_number": "衛部健食字第T00001號",
        "approved_health_claim_categories": [],
        "approved_health_claim_text": "",
    }


def _make_fake_enrichment(ingredients: list[str]):
    def _fake(**kwargs):
        tfda_product = {
            "product_name": "測試魚油軟膠囊",
            "matched_product_name": "測試魚油軟膠囊",
            "matched_applicant": "測試生技股份有限公司",
            "health_food_permit_number": "衛部健食字第T00001號",
            "ingredients": ingredients,
            "record_source": "tfda",
            "source_url": None,
            "cache_updated_at": "2026-08-01",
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

    return _fake


def test_non_empty_official_component_items_enters_state_f_even_if_unparsable(monkeypatch):
    """測試 8：official_component_items 非空即進入狀態 F，即使含量完全無法
    解析、代碼完全不在 glossary 裡。
    """
    monkeypatch.setattr(
        main, "run_exact_product_ingredient_enrichment", _make_fake_enrichment(["未知官方成分 X 20 mg"])
    )
    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _confirmed_no_local_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["official_component_items"] != []
    assert report["ingredient_display_state"] == "F"


def test_all_unknown_glossary_still_enters_state_f_not_no_data(monkeypatch):
    """測試 9：glossary 全部查無時，不得錯誤進入「沒有成分」（狀態 C）狀態。"""
    monkeypatch.setattr(
        main,
        "run_exact_product_ingredient_enrichment",
        _make_fake_enrichment(["未知成分甲 1 ~ 2 mg/g", "未知成分乙 不少於 5 mg/g"]),
    )
    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _confirmed_no_local_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["ingredient_display_state"] == "F"
    assert len(report["official_component_items"]) == 2
    assert report["conclusion_text"] != "已找到這項產品，但目前可查詢的資料未提供可確認的成分內容。"


# ---------------------------------------------------------------------------
# 測試 10：TFDA 原始欄位為空時，才不得建立 official_component_items。
# ---------------------------------------------------------------------------


def test_empty_tfda_ingredients_field_produces_no_official_component_items(monkeypatch):
    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _make_fake_enrichment([]))
    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _confirmed_no_local_ingredients_product(),
            "attempted_sources": ["supabase"],
        },
    }
    main._attach_ingredient_enrichment(pipeline_result)
    report = generate_ingredient_report(pipeline_result)

    assert report["official_component_items"] == []
    assert report["ingredient_display_state"] == "C"


def test_build_official_component_items_empty_input_returns_empty_list():
    assert build_official_component_items([], source="TFDA", source_url=None) == []
    assert build_official_component_items(None, source="TFDA", source_url=None) == []
    # 空字串／None 元素視為沒有內容，不建立項目，但不影響其他非空元素。
    assert build_official_component_items(["", None, "EPA 391 ~ 529 mg/g"], source="TFDA", source_url=None).__len__() == 1


# ---------------------------------------------------------------------------
# 測試 11：不得使用 LLM 補寫未知成分——說明文字固定、可重現，不隨呼叫變動。
# ---------------------------------------------------------------------------


def test_unknown_component_description_is_deterministic_not_llm_generated():
    first_call = build_official_component_items(["未知官方成分 X 20 mg"], source="TFDA", source_url=None)
    second_call = build_official_component_items(["未知官方成分 X 20 mg"], source="TFDA", source_url=None)
    assert first_call == second_call
    assert first_call[0]["elder_friendly_description"] == UNKNOWN_DESCRIPTION
    assert first_call[0]["plain_description"] == ""
