"""迴歸測試：main.py 只在 registration_query 且 product_retrieval_stage 為
skipped 時，才使用清理過的原始問句重新嘗試既有的 Supabase→Neo4j→TFDA 查詢
流程，不影響其他意圖，也不影響已經有結果（found／not_found／unavailable）
的既有查詢狀態。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import generate_registration_report
from templates import build_registration_flex


def _section_titles(flex: dict) -> list:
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


def test_skipped_stage_triggers_fallback_retrieval_with_cleaned_text(monkeypatch):
    """規則 2-4：skipped 時用清理過的文字重跑既有查詢流程，三個來源皆被嘗試。"""
    captured = {}

    def fake_run_product_retrieval(**kwargs):
        captured.update(kwargs)
        return {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": kwargs,
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "product_retrieval_stage": {
            "status": "skipped",
            "source": None,
            "product": None,
            "attempted_sources": [],
            "query": {"brand_name": None, "product_name": None},
        },
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    # 規則 5：不得自行拆出或捏造品牌，brand_name 必須維持 None。
    assert captured == {"brand_name": None, "product_name": "雙鶴極品靈芝"}
    stage = pipeline_result["product_retrieval_stage"]
    assert stage["status"] == "not_found"
    assert stage["attempted_sources"] == [
        "supabase(connected_no_match)",
        "neo4j(connected_no_match)",
        "tfda(connected_no_match)",
    ]


def test_meaningless_question_keeps_skipped_status(monkeypatch):
    """規則：清理後為空字串時，才允許維持 skipped，不呼叫查詢流程。"""
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = {
        "original_input": {"text": "有登記合法嗎"},
        "product_retrieval_stage": {
            "status": "skipped",
            "source": None,
            "product": None,
            "attempted_sources": [],
            "query": {"brand_name": None, "product_name": None},
        },
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    assert called["count"] == 0
    assert pipeline_result["product_retrieval_stage"]["status"] == "skipped"


def test_already_found_stage_is_not_overwritten(monkeypatch):
    """不影響已經有結果的既有查詢狀態（不是 skipped 就不重跑）。"""
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    original_stage = {
        "status": "found",
        "source": "tfda",
        "product": {"product_name": "雙鶴極品靈芝", "license_no": "衛部健食字第X0001號"},
        "attempted_sources": ["tfda"],
        "query": {"brand_name": None, "product_name": "雙鶴極品靈芝"},
    }
    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "product_retrieval_stage": dict(original_stage),
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    assert called["count"] == 0
    assert pipeline_result["product_retrieval_stage"] == original_stage


def test_build_outgoing_message_only_attaches_fallback_for_registration_query(monkeypatch):
    """規則 7：不修改其他意圖——即使 pipeline 是 skipped，effect_query 也不可以
    觸發 registration_query 專用的 fallback 查詢。
    """
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    def fake_find_similar_brand_candidates(**kwargs):
        return {"status": "not_found", "source": None, "candidates": []}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "combined_semantic_result": {
            "entities": {},
            "label_information": {},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "skipped",
            "source": None,
            "product": None,
            "attempted_sources": [],
            "query": {"brand_name": None, "product_name": None},
        },
    }

    main._build_outgoing_message(pipeline_result, "effect_query")
    assert called["count"] == 0

    main._build_outgoing_message(pipeline_result, "registration_query")
    assert called["count"] == 1


def test_not_found_after_fallback_still_shows_four_section_simplified_card():
    """規則 6：查無時維持目前保守文字，不判定違法；卡片仍只顯示四區精簡卡。"""
    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "combined_semantic_result": {
            "entities": {},
            "label_information": {},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": {"brand_name": None, "product_name": "雙鶴極品靈芝"},
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }

    report = generate_registration_report(pipeline_result)
    flex = build_registration_flex(report)
    titles = _section_titles(flex)

    assert titles == ["查詢結果", "查詢範圍", "建議下一步", "資料來源"]
    # 查無健康食品許可證不等於「產品違法」，但可以誠實提醒使用者「不等於產品
    # 違法」這件事本身（新版查無文字明確加上這句安心提醒），不可以出現「產品
    # 不合法」這種直接判定違法的斷言用語。
    assert "產品不合法" not in report["conclusion_text"]
    assert "不等於產品違法" in report["conclusion_text"]


# ---------------------------------------------------------------------------
# _attach_registration_tfda_verification：Supabase／Neo4j found 後才交叉核對
# TFDA，不得只依 Supabase／Neo4j found 就宣稱官方登記資料。
# ---------------------------------------------------------------------------


def test_tfda_verification_skipped_when_not_found(monkeypatch):
    called = {"count": 0}

    def fake_find_product_by_stable_id(stable_id):
        called["count"] += 1
        return None

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None},
    }
    main._attach_registration_tfda_verification(pipeline_result)

    assert called["count"] == 0
    assert "registration_tfda_verification_stage" not in pipeline_result


def test_tfda_verification_skipped_when_source_is_already_tfda(monkeypatch):
    called = {"count": 0}

    def fake_find_product_by_stable_id(stable_id):
        called["count"] += 1
        return None

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "tfda",
            "product": {"health_food_permit_number": "衛部健食字第A00458號"},
        },
    }
    main._attach_registration_tfda_verification(pipeline_result)

    assert called["count"] == 0
    assert "registration_tfda_verification_stage" not in pipeline_result


def test_tfda_verification_calls_stable_id_lookup_with_permit_number(monkeypatch):
    captured = {}

    def fake_find_product_by_stable_id(stable_id):
        captured["stable_id"] = stable_id
        return {"product_name": "雙鶴極品靈芝", "matched_product_name": "雙鶴極品靈芝"}

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "雙鶴極品靈芝",
                "health_food_permit_number": "衛署健食字第A00003號",
            },
        },
    }
    main._attach_registration_tfda_verification(pipeline_result)

    assert captured["stable_id"] == "tfda:衛署健食字第A00003號"
    stage = pipeline_result["registration_tfda_verification_stage"]
    assert stage["status"] == "found"
    assert stage["tfda_product"]["product_name"] == "雙鶴極品靈芝"


def test_tfda_verification_no_permit_number_does_not_call_lookup(monkeypatch):
    called = {"count": 0}

    def fake_find_product_by_stable_id(stable_id):
        called["count"] += 1
        return None

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {"product_name": "一般食品", "health_food_permit_number": None},
        },
    }
    main._attach_registration_tfda_verification(pipeline_result)

    assert called["count"] == 0
    assert pipeline_result["registration_tfda_verification_stage"]["status"] == "no_permit_number"


def test_build_outgoing_message_only_attaches_tfda_verification_for_registration_query(monkeypatch):
    """規則：不修改其他意圖——即使 pipeline 是 supabase found，effect_query 也
    不可以觸發 registration_query 專用的 TFDA 交叉核對。
    """
    called = {"count": 0}

    def fake_find_product_by_stable_id(stable_id):
        called["count"] += 1
        return None

    monkeypatch.setattr(main, "find_product_by_stable_id", fake_find_product_by_stable_id)

    def fake_find_similar_brand_candidates(**kwargs):
        return {"status": "not_found", "source": None, "candidates": []}

    monkeypatch.setattr(main, "find_similar_brand_candidates", fake_find_similar_brand_candidates)

    pipeline_result = {
        "original_input": {"text": "雙鶴極品靈芝有登記合法嗎"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "雙鶴極品靈芝",
                "health_food_permit_number": "衛署健食字第A00003號",
            },
            "attempted_sources": ["supabase"],
        },
    }

    main._build_outgoing_message(pipeline_result, "effect_query")
    assert called["count"] == 0

    main._build_outgoing_message(pipeline_result, "registration_query")
    assert called["count"] == 1
