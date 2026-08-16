"""迴歸測試：兩項真實 LINE 畫面顯示一致性問題的修正。

1. registration_query 已透過 _attach_registration_tfda_verification() 完成
   TFDA 官方資料快取交叉核對，但畫面仍顯示「TFDA：未執行查詢」，讓使用者
   誤以為 TFDA 從未被查詢過。
2. ingredient_query 狀態 D（not_found）畫面有重複、語意矛盾、以及指向不存在
   資料來源區塊的文字（「已辨識出產品名稱」「已改查官方資料」「詳見下方
   『資料來源』說明」等）。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import generate_ingredient_report, generate_registration_report
from templates import build_ingredient_flex, build_registration_flex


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


def _shuang_he_candidate():
    return {
        "product_name": "雙鶴極品靈芝",
        "brand_name": "勇健工業股份有限公司",
        "matched_product_name": "雙鶴極品靈芝",
        "matched_applicant": "勇健工業股份有限公司",
        "health_food_permit_number": "衛署健食字第A00003號",
        "license_no": "衛署健食字第A00003號",
    }


def _found_via_supabase_pipeline_result() -> dict:
    return {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "pipeline": {"input_type": "text"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": _shuang_he_candidate(),
            "candidates": [_shuang_he_candidate()],
            "query": {"brand_name": None, "product_name": "雙鶴極品靈芝"},
            "attempted_sources": ["supabase"],
        },
    }


# ---------------------------------------------------------------------------
# 測試 1／2／3：official_confirmed 時，tfda_verification_status 必須為
# found，畫面不得顯示「TFDA：未執行查詢」，必須顯示「已核對，找到相符
# 紀錄」。
# ---------------------------------------------------------------------------


def test_official_confirmed_requires_tfda_verification_status_found(monkeypatch):
    def fake_find_product_by_stable_id(stable_id):
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
            "cache_updated_at": "2026-07-31",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _found_via_supabase_pipeline_result()
    main._attach_registration_tfda_verification(pipeline_result)

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] == "official_confirmed"
    # 規則二新增防護：official_confirmed 必須搭配 tfda_verification_status
    # == "found"，兩者不一致即為本次要修正的矛盾畫面，測試必須失敗。
    assert report["tfda_verification_status"] == "found"
    assert report["tfda_verification_attempted"] is True
    assert report["tfda_verification_mode"] == "official_cache"


def test_official_confirmed_card_does_not_show_tfda_not_queried(monkeypatch):
    def fake_find_product_by_stable_id(stable_id):
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
            "cache_updated_at": "2026-07-31",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _found_via_supabase_pipeline_result()
    main._attach_registration_tfda_verification(pipeline_result)
    report = generate_registration_report(pipeline_result)

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)

    assert "TFDA：未執行查詢" not in flex_text
    assert "TFDA 未核對" not in flex_text
    assert "TFDA unavailable" not in flex_text
    assert "已在 TFDA 公開資料查到相符的健康食品許可紀錄。" in flex_text


def test_tfda_cross_check_success_shows_verified_and_matched_label(monkeypatch):
    def fake_find_product_by_stable_id(stable_id):
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
            "cache_updated_at": "2026-07-31",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _found_via_supabase_pipeline_result()
    main._attach_registration_tfda_verification(pipeline_result)
    report = generate_registration_report(pipeline_result)

    # Product Verification Presentation Cleanup：Supabase／Neo4j 是系統儲存
    # 技術名稱，不得顯示給使用者；這裡是透過 TFDA 官方資料快取交叉核對取得
    # 相符紀錄，改顯示 TFDA 官方來源說明與快取日期。
    assert report["source_detail_note"] == ("TFDA 官方公開資料快取：已核對，找到相符紀錄\n快取更新日期：2026-07-31")
    assert "Supabase" not in report["source_detail_note"]
    assert "Neo4j" not in report["source_detail_note"]

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "TFDA 官方公開資料快取：已核對，找到相符紀錄" in flex_text


# ---------------------------------------------------------------------------
# 測試 4：TFDA 快取更新日期必須讀取實際欄位，不得寫死。
# ---------------------------------------------------------------------------


def test_tfda_cache_updated_at_reads_actual_field_not_hardcoded(monkeypatch):
    def fake_find_product_by_stable_id(stable_id):
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
            "cache_updated_at": "2099-01-15",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _found_via_supabase_pipeline_result()
    main._attach_registration_tfda_verification(pipeline_result)
    report = generate_registration_report(pipeline_result)

    assert report["tfda_cache_updated_at"] == "2099-01-15"
    assert "2099-01-15" in report["source_detail_note"]
    assert "2026-07-31" not in report["source_detail_note"]


# ---------------------------------------------------------------------------
# 測試 5：TFDA 核對失敗不得顯示成 not_found（查無）。
# ---------------------------------------------------------------------------


def test_tfda_verification_failure_is_not_displayed_as_not_found(monkeypatch):
    def fake_find_product_by_stable_id(stable_id):
        raise ConnectionError("TFDA 本機快取讀取失敗")

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _found_via_supabase_pipeline_result()
    main._attach_registration_tfda_verification(pipeline_result)

    stage = pipeline_result["registration_tfda_verification_stage"]
    assert stage["tfda_verification_status"] == "failed"
    assert stage["tfda_verification_status"] != "not_found"

    report = generate_registration_report(pipeline_result)
    assert report["tfda_verification_status"] == "failed"
    assert report["registration_verification_status"] == "lookup_failed"

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "核對失敗，暫時無法完成確認" in flex_text
    assert "已核對，未找到相符紀錄" not in flex_text


# ---------------------------------------------------------------------------
# 測試 6～13：ingredient_query 狀態 D 顯示一致性。
# ---------------------------------------------------------------------------


def _cambridge_lingzhi_d_state_pipeline_result() -> dict:
    return {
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


def test_ingredient_d_state_does_not_show_recognized_product_wording():
    """測試 6：D 狀態不顯示「已辨識產品」。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    flex = build_ingredient_flex(report)
    assert "已辨識產品" not in _flex_text(flex)


def test_ingredient_d_state_does_not_show_database_not_yet_included_wording():
    """測試 7：D 狀態不顯示「資料庫尚未收錄」。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    flex = build_ingredient_flex(report)
    assert "資料庫尚未收錄" not in _flex_text(flex)


def test_ingredient_d_state_does_not_show_switched_to_official_data_wording():
    """測試 8：D 狀態不顯示「已改查官方資料」。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    flex = build_ingredient_flex(report)
    assert "已改查官方資料" not in _flex_text(flex)


def test_ingredient_d_state_does_not_reference_source_section_unless_it_exists():
    """測試 9：D 狀態不顯示「詳見下方資料來源」，除非資料來源區塊確實存在。

    D 狀態現在固定有「資料來源」區塊（見 _build_ingredient_not_found_flex），
    因此這裡驗證兩件事：(a) 不再出現指向下方資料來源的誤導性措辭本身；
    (b) 卡片確實有一個叫「資料來源」的區塊可以對應。
    """
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "詳見下方「資料來源」說明" not in flex_text
    assert "詳見下方資料來源" not in flex_text
    assert "資料來源" in _section_titles(flex)


def test_ingredient_d_state_hides_ingredient_list_section():
    """測試 10：D 狀態不顯示「成分列表」區塊。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    flex = build_ingredient_flex(report)
    assert "成分列表" not in _section_titles(flex)


def test_ingredient_d_state_conclusion_appears_exactly_once():
    """測試 11：「目前查不到這項產品的可驗證成分資料」在整張 Flex 中只出現一次。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    assert report["conclusion_text"] == "目前查不到這項產品的可驗證成分資料。"

    flex = build_ingredient_flex(report)
    occurrences = sum(1 for text in _all_strings(flex) if report["conclusion_text"] in text)
    assert occurrences == 1

    # 語意相同的舊文字不得再出現。
    flex_text = _flex_text(flex)
    assert "目前未取得可驗證的成分資料" not in flex_text
    assert "本次未能辨識出明確的成分" not in flex_text


def test_ingredient_d_state_purple_pigment_shown_as_user_mentioned_only():
    """測試 12：花青素只顯示為使用者提及、尚未驗證。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    assert report["verified_ingredients"] == []
    assert report["active_ingredients"] == []
    assert report["user_mentioned_ingredients"] == ["花青素"]
    assert report["user_mentioned_ingredients_note"] == "使用者提及成分：花青素（尚未經資料來源確認）"

    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert "使用者提及成分：花青素（尚未經資料來源確認）" in flex_text
    assert "主要營養／機能成分" not in _section_titles(flex)


def test_ingredient_d_state_shows_user_input_product_name():
    """測試 13：D 狀態顯示使用者輸入的產品名稱。"""
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)

    assert "您輸入的產品名稱" in flex_text
    assert report["product_name"] in flex_text


def test_ingredient_d_state_source_note_reflects_actual_attempted_sources():
    """D 狀態「資料來源」區塊必須依實際 attempted_sources 顯示，不得寫死，
    也不得出現「已辨識出產品名稱」等舊版冗長段落。
    """
    report = generate_ingredient_report(_cambridge_lingzhi_d_state_pipeline_result())
    assert report["note"] == (
        "Supabase：已查詢，未找到相符紀錄；Neo4j：已查詢，未找到相符紀錄；"
        "TFDA 官方資料快取：已查詢，未找到相符紀錄。"
    )
    flex = build_ingredient_flex(report)
    flex_text = _flex_text(flex)
    assert report["note"] in flex_text
    assert "已辨識出產品名稱" not in flex_text


# ---------------------------------------------------------------------------
# 測試 14：雙鶴既有 official_confirmed 流程不得退步。
# ---------------------------------------------------------------------------


def test_shuang_he_official_confirmed_flow_still_works(monkeypatch):
    def fake_run_product_retrieval(**kwargs):
        return {
            "status": "found",
            "source": "supabase",
            "product": _shuang_he_candidate(),
            "candidates": [_shuang_he_candidate()],
            "attempted_sources": ["supabase"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    def fake_find_product_by_stable_id(stable_id):
        assert stable_id == "tfda:衛署健食字第A00003號"
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
            "cache_updated_at": "2026-07-31",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": "雙鶴", "product_name": "極品靈芝"},
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }
    main._attach_registration_fallback_retrieval(pipeline_result)
    main._attach_registration_tfda_verification(pipeline_result)

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] == "official_confirmed"
    assert report["matched_product_name"] == "雙鶴極品靈芝"
    assert report["matched_applicant"] == "勇健工業股份有限公司"
    assert report["health_food_permit_number"] == "衛署健食字第A00003號"
    assert report["tfda_verification_status"] == "found"

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "TFDA：未執行查詢" not in flex_text
    assert "TFDA 官方公開資料快取：已核對，找到相符紀錄" in flex_text
