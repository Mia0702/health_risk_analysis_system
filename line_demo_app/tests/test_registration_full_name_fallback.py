"""迴歸測試：registration_query 完整品名 fallback（P0 修正）。

背景：「雙鶴極品靈芝有登記合法嗎」語意萃取不穩定，有時會拆成
brand_name="雙鶴"、product_name="極品靈芝"，導致既有嚴格品牌檢查誤判
not_found（真實資料 applicant="勇健工業股份有限公司"，跟「雙鶴」沒有別名
關係）。本次修正不新增品牌別名，改用「移除查詢語氣詞彙後的完整原始品名」
重新查詢一次（brand_name 固定為 None，不做硬性排除），並嚴格要求完整品名
精確相符才可能視為精確命中，否則一律 confirmation_required，仍必須透過既有
TFDA 交叉核對才能 official_confirmed。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import (
    classify_registration_fallback_match,
    derive_registration_fallback_product_query,
    generate_registration_report,
)


def _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝"):
    return {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": brand_name, "product_name": product_name},
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }


def _shuang_he_candidate():
    return {
        "product_name": "雙鶴極品靈芝",
        "brand_name": "勇健工業股份有限公司",
        "matched_product_name": "雙鶴極品靈芝",
        "matched_applicant": "勇健工業股份有限公司",
        "health_food_permit_number": "衛署健食字第A00003號",
        "license_no": "衛署健食字第A00003號",
    }


# ---------------------------------------------------------------------------
# 測試 1：brand_name="雙鶴"、product_name="極品靈芝" 結構化查詢查無後，
# fallback_product_query 必須為「雙鶴極品靈芝」。
# ---------------------------------------------------------------------------


def test_fallback_query_strips_question_phrases_to_full_product_name():
    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    assert derive_registration_fallback_product_query(pipeline_result) == "雙鶴極品靈芝"


# ---------------------------------------------------------------------------
# 測試 2：fallback 完整品名精確命中 product_name="雙鶴極品靈芝"。
# ---------------------------------------------------------------------------


def test_classify_fallback_match_exact_full_name_hit():
    retrieval_result = {
        "status": "found",
        "source": "supabase",
        "product": _shuang_he_candidate(),
        "candidates": [_shuang_he_candidate()],
        "attempted_sources": ["supabase"],
    }
    result = classify_registration_fallback_match("雙鶴極品靈芝", retrieval_result)
    assert result["match_kind"] == "exact"
    assert result["matched_product"]["matched_product_name"] == "雙鶴極品靈芝"


# ---------------------------------------------------------------------------
# 測試 3：不得因 extracted brand="雙鶴" 與 applicant="勇健工業股份有限公司"
# 不同而排除精確品名結果——fallback 階段查詢時 brand_name 必須固定為 None，
# 不可以拿 GPT 猜測出來的品牌硬性排除。
# ---------------------------------------------------------------------------


def test_fallback_retrieval_does_not_exclude_exact_hit_due_to_brand_mismatch(monkeypatch):
    captured = {}

    def fake_run_product_retrieval(**kwargs):
        captured.update(kwargs)
        return {
            "status": "found",
            "source": "supabase",
            "product": _shuang_he_candidate(),
            "candidates": [_shuang_he_candidate()],
            "attempted_sources": ["supabase"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    main._attach_registration_fallback_retrieval(pipeline_result)

    # fallback 查詢一律不得夾帶猜測出來的品牌作為硬性排除條件。
    assert captured["brand_name"] is None
    assert captured["product_name"] == "雙鶴極品靈芝"

    stage = pipeline_result["product_retrieval_stage"]
    assert stage["status"] == "found"
    assert stage["product"]["matched_product_name"] == "雙鶴極品靈芝"
    assert stage["product"]["matched_applicant"] == "勇健工業股份有限公司"

    fallback_stage = pipeline_result["registration_fallback_stage"]
    assert fallback_stage["strategy"] == "full_name_fallback"
    assert fallback_stage["match_kind"] == "exact"
    assert fallback_stage["fallback_product_query"] == "雙鶴極品靈芝"
    assert fallback_stage["extracted_brand_name"] == "雙鶴"
    assert fallback_stage["extracted_product_name"] == "極品靈芝"


# ---------------------------------------------------------------------------
# 測試 4：fallback 命中唯一產品後，必須以衛署健食字第A00003號查 TFDA
# （沿用既有的 _attach_registration_tfda_verification()，不新增查詢機制）。
# ---------------------------------------------------------------------------


def test_fallback_exact_hit_still_triggers_existing_tfda_cross_check(monkeypatch):
    def fake_run_product_retrieval(**kwargs):
        return {
            "status": "found",
            "source": "supabase",
            "product": _shuang_he_candidate(),
            "candidates": [_shuang_he_candidate()],
            "attempted_sources": ["supabase"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    captured_stable_id = {}

    def fake_find_product_by_stable_id(stable_id):
        captured_stable_id["value"] = stable_id
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    main._attach_registration_fallback_retrieval(pipeline_result)
    main._attach_registration_tfda_verification(pipeline_result)

    assert captured_stable_id["value"] == "tfda:衛署健食字第A00003號"
    assert pipeline_result["registration_tfda_verification_stage"]["status"] == "found"


# ---------------------------------------------------------------------------
# 測試 5：TFDA 回傳 product_name="雙鶴極品靈芝"、applicant="勇健工業股份有限
# 公司" 時，最終必須是 official_confirmed。
# ---------------------------------------------------------------------------


def test_fallback_exact_hit_with_matching_tfda_cross_check_is_official_confirmed(monkeypatch):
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
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    main._attach_registration_fallback_retrieval(pipeline_result)
    main._attach_registration_tfda_verification(pipeline_result)

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] == "official_confirmed"
    assert report["matched_product_name"] == "雙鶴極品靈芝"
    assert report["matched_applicant"] == "勇健工業股份有限公司"
    assert report["health_food_permit_number"] == "衛署健食字第A00003號"
    assert report["registration_query_strategy"] == "full_name_fallback"
    assert report["fallback_product_query"] == "雙鶴極品靈芝"
    assert report["extracted_brand_name"] == "雙鶴"
    assert report["extracted_product_name"] == "極品靈芝"
    assert report["tfda_matched_product_name"] == "雙鶴極品靈芝"
    assert report["tfda_matched_applicant"] == "勇健工業股份有限公司"


# ---------------------------------------------------------------------------
# 測試 6：只有「靈芝」部分相符時不得 official_confirmed。
# ---------------------------------------------------------------------------


def test_classify_fallback_match_generic_ingredient_overlap_is_not_exact():
    retrieval_result = {
        "status": "found",
        "source": "supabase",
        "product": {"product_name": "如新華茂超級靈芝", "matched_product_name": "如新華茂超級靈芝"},
        "candidates": [{"product_name": "如新華茂超級靈芝", "matched_product_name": "如新華茂超級靈芝"}],
        "attempted_sources": ["supabase"],
    }
    result = classify_registration_fallback_match("雙鶴極品靈芝", retrieval_result)
    assert result["match_kind"] != "exact"
    assert result["match_kind"] == "ambiguous"

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    pipeline_result["registration_fallback_stage"] = {
        "strategy": "full_name_fallback",
        "fallback_product_query": "雙鶴極品靈芝",
        "match_kind": "ambiguous",
        "extracted_brand_name": "雙鶴",
        "extracted_product_name": "極品靈芝",
    }
    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] != "official_confirmed"
    assert report["registration_verification_status"] == "confirmation_required"


# ---------------------------------------------------------------------------
# 測試 7：有兩筆相似靈芝產品時回 confirmation_required，不得自行擇一。
# ---------------------------------------------------------------------------


def test_classify_fallback_match_multiple_similar_candidates_requires_confirmation(monkeypatch):
    def fake_run_product_retrieval(**kwargs):
        return {
            "status": "found",
            "source": "supabase",
            "product": {"product_name": "雙鶴特級靈芝", "matched_product_name": "雙鶴特級靈芝"},
            "candidates": [
                {"product_name": "雙鶴特級靈芝", "matched_product_name": "雙鶴特級靈芝"},
                {"product_name": "雙鶴頂級靈芝", "matched_product_name": "雙鶴頂級靈芝"},
            ],
            "attempted_sources": ["supabase"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    main._attach_registration_fallback_retrieval(pipeline_result)

    fallback_stage = pipeline_result["registration_fallback_stage"]
    assert fallback_stage["match_kind"] == "ambiguous"
    # ambiguous 不得覆蓋成 found，避免誤觸發 TFDA 交叉核對。
    assert pipeline_result["product_retrieval_stage"]["status"] == "not_found"

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] == "confirmation_required"


# ---------------------------------------------------------------------------
# 測試 8：許可證相同但產品名稱不符時不得 official_confirmed。
# ---------------------------------------------------------------------------


def test_same_permit_but_mismatched_product_name_is_not_confirmed(monkeypatch):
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
        # 同一個許可證字號，但 TFDA 回傳的產品名稱完全不同（例如資料誤植或
        # 同公司名下其他品項），不得因為許可證字號相同就宣稱官方確認。
        return {
            "product_name": "勇健靈芝多醣體膠囊",
            "matched_product_name": "勇健靈芝多醣體膠囊",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    main._attach_registration_fallback_retrieval(pipeline_result)
    main._attach_registration_tfda_verification(pipeline_result)

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] != "official_confirmed"


# ---------------------------------------------------------------------------
# 測試 9：產品名稱相同但申請商明顯不符時不得 official_confirmed。
# ---------------------------------------------------------------------------


def test_same_product_name_but_mismatched_applicant_is_not_confirmed(monkeypatch):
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
        return {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "完全不相關股份有限公司",
            "matched_applicant": "完全不相關股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
        }

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")
    main._attach_registration_fallback_retrieval(pipeline_result)
    main._attach_registration_tfda_verification(pipeline_result)

    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] != "official_confirmed"


# ---------------------------------------------------------------------------
# 測試 10：structured search 原本可正常命中的案例不得改走 fallback。
# ---------------------------------------------------------------------------


def test_structured_search_hit_is_not_diverted_to_fallback(monkeypatch):
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    original_stage = {
        "status": "found",
        "source": "supabase",
        "product": _shuang_he_candidate(),
        "candidates": [_shuang_he_candidate()],
        "attempted_sources": ["supabase"],
        "query": {"brand_name": "雙鶴", "product_name": "雙鶴極品靈芝"},
    }
    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": dict(original_stage),
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    assert called["count"] == 0
    assert "registration_fallback_stage" not in pipeline_result
    assert pipeline_result["product_retrieval_stage"] == original_stage

    report = generate_registration_report(pipeline_result)
    assert report["registration_query_strategy"] == "structured"


# ---------------------------------------------------------------------------
# 測試 11：其他 intent 不得受到影響——即使 pipeline 是 not_found，ingredient_query
# 也不可以觸發 registration_query 專用的完整品名 fallback。
# ---------------------------------------------------------------------------


def test_other_intents_are_not_affected_by_full_name_fallback(monkeypatch):
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    def fake_find_similar_brand_candidates(**kwargs):
        return {"status": "not_found", "source": None, "candidates": []}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = _shuang_he_pipeline(brand_name="雙鶴", product_name="極品靈芝")

    main._build_outgoing_message(pipeline_result, "ingredient_query")

    assert called["count"] == 0
    assert "registration_fallback_stage" not in pipeline_result
