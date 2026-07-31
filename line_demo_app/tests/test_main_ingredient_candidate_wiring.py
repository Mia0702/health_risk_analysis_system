"""迴歸測試：main.py 只在 ingredient_query 觸發同品牌近似產品候選搜尋，
不影響共用同一個報告產生器的 effect_query／usage_query／general_knowledge_query，
也不影響其他意圖；並驗證 postback data 解析邏輯。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main


def test_parse_postback_data_extracts_action_and_stable_id():
    params = main._parse_postback_data("action=confirm_ingredient_product&stable_id=tfda:衛部健食字第A00458號")
    assert params["action"] == "confirm_ingredient_product"
    assert params["stable_id"] == "tfda:衛部健食字第A00458號"


def test_parse_postback_data_handles_empty_string():
    assert main._parse_postback_data("") == {}
    assert main._parse_postback_data(None) == {}


def test_attach_similar_brand_candidates_skipped_when_already_found(monkeypatch):
    called = {"count": 0}

    def fake_find_similar_brand_candidates(**kwargs):
        called["count"] += 1
        return {"status": "found", "source": "tfda", "candidates": []}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "query": {"brand_name": "大研生醫", "product_name": "德國頂級魚油"},
        }
    }
    main._attach_similar_brand_candidates(pipeline_result)

    assert called["count"] == 0
    assert "product_similar_candidates_stage" not in pipeline_result


def test_attach_similar_brand_candidates_runs_when_not_found_and_brand_given(monkeypatch):
    captured = {}

    def fake_find_similar_brand_candidates(**kwargs):
        captured.update(kwargs)
        return {"status": "found", "source": "tfda", "candidates": [{"name": "x"}]}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "not_found",
            "query": {"brand_name": "大研生醫", "product_name": "德國頂級魚油"},
        }
    }
    main._attach_similar_brand_candidates(pipeline_result)

    assert captured == {"brand_name": "大研生醫", "product_name": "德國頂級魚油", "max_results": 3}
    assert pipeline_result["product_similar_candidates_stage"]["candidates"] == [{"name": "x"}]


def test_attach_similar_brand_candidates_skipped_when_no_brand(monkeypatch):
    called = {"count": 0}

    def fake_find_similar_brand_candidates(**kwargs):
        called["count"] += 1
        return {"status": "found", "source": "tfda", "candidates": []}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "not_found",
            "query": {"brand_name": None, "product_name": "德國頂級魚油"},
        }
    }
    main._attach_similar_brand_candidates(pipeline_result)

    assert called["count"] == 0
    assert "product_similar_candidates_stage" not in pipeline_result


def test_build_outgoing_message_only_attaches_candidates_for_ingredient_query(monkeypatch):
    """規則：只修正 ingredient_query，不改其他意圖——即使 effect_query 共用同一個
    report_fn，也不可以觸發同品牌近似產品候選搜尋。
    """
    called = {"count": 0}

    def fake_find_similar_brand_candidates(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "candidates": []}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = {
        "combined_semantic_result": {
            "entities": {"ingredients": []},
            "label_information": {"product_name": "德國頂級魚油", "brand_name": "大研生醫"},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": [],
            "query": {"brand_name": "大研生醫", "product_name": "德國頂級魚油"},
        },
    }

    main._build_outgoing_message(pipeline_result, "effect_query")
    assert called["count"] == 0

    main._build_outgoing_message(pipeline_result, "ingredient_query")
    assert called["count"] == 1
