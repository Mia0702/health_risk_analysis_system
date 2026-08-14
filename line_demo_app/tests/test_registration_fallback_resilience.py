"""P0 迴歸測試：Product Retrieval 來源發生錯誤（product_retrieval_stage.status
== "unavailable"，見 research_pipeline_service.py 的 P0 修正）不得讓
registration_query 整個卡住——既有的 fallback 重試（_attach_registration_
fallback_retrieval）必須仍有機會執行，_build_outgoing_message() 也必須能
正常組出報告，而不是被當成 pipeline 失敗直接回覆錯誤訊息。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main


def _unavailable_stage(brand_name="大研生醫", product_name="德國頂級魚油"):
    return {
        "status": "unavailable",
        "source": None,
        "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["supabase(error)"],
        "message": "產品資料來源本次發生錯誤，暫時無法查證官方產品資料庫；語意萃取結果不受影響。",
        "error_category": "product_source_unavailable",
    }


# ---------------------------------------------------------------------------
# 測項 3：registration_query + 第一次 product retrieval unavailable
#         → _build_outgoing_message 仍可執行，不回覆一般失敗訊息。
# ---------------------------------------------------------------------------


def test_registration_query_continues_when_product_retrieval_unavailable(monkeypatch):
    def fake_run_product_retrieval(**kwargs):
        return {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": kwargs,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = {
        "status": "success",
        "original_input": {"text": "大研生醫德國頂級魚油有合法登記嗎？"},
        "combined_semantic_result": {
            "entities": {"products": ["德國頂級魚油"], "brands": ["大研生醫"]},
            "label_information": {"product_name": "德國頂級魚油", "brand_name": "大研生醫"},
            "claims": [],
        },
        "product_retrieval_stage": _unavailable_stage(),
    }

    # 不得拋出例外，也不得走到 is_pipeline_failed() 的一般失敗訊息分支
    # （pipeline_result["status"] == "success"，不是 "failed"）。
    message = main._build_outgoing_message(pipeline_result, "registration_query")

    assert message[0] != "text" or "很抱歉，目前無法擷取這個網址的內容" not in message[1]
    assert message[0] in {"flex", "text", "disambiguation"}


def test_build_outgoing_message_does_not_treat_unavailable_as_pipeline_failure():
    """product_retrieval_stage.status == "unavailable" 本身不是頂層 pipeline
    失敗（pipeline_result["status"] 仍是 "success"），is_pipeline_failed() 的
    判斷只看頂層 status，不應該被 product_retrieval_stage 的降級狀態誤判。
    """
    from report_agent import is_pipeline_failed

    pipeline_result = {
        "status": "success",
        "original_input": {"text": "大研生醫德國頂級魚油有合法登記嗎？"},
        "product_retrieval_stage": _unavailable_stage(),
    }
    assert is_pipeline_failed(pipeline_result) is False


# ---------------------------------------------------------------------------
# 測項 4：registration TFDA fallback（_attach_registration_fallback_retrieval）
#         在 unavailable 狀態下仍有機會被觸發（本身已有 try/except，安全重試）。
# ---------------------------------------------------------------------------


def test_fallback_retrieval_triggers_on_unavailable_status(monkeypatch):
    captured = {}

    def fake_run_product_retrieval(**kwargs):
        captured.update(kwargs)
        return {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": kwargs,
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        }

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    pipeline_result = {
        "original_input": {"text": "大研生醫德國頂級魚油有合法登記嗎？"},
        "product_retrieval_stage": _unavailable_stage(),
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    # fallback 重試必須真的被呼叫（不是因為 status 不符合條件而直接跳過）。
    assert captured.get("brand_name") is None
    assert captured.get("product_name")


def test_fallback_retrieval_still_resilient_if_second_attempt_also_fails(monkeypatch):
    """第二次 fallback 重試若也遇到同樣的來源錯誤，既有 try/except 必須繼續
    保護，不得讓例外往外逃逸，product_retrieval_stage 維持原本的降級狀態。
    """

    def _raise_again(**kwargs):
        raise RuntimeError("PGRST205 still broken")

    monkeypatch.setattr(main, "run_product_retrieval", _raise_again)

    original_stage = _unavailable_stage()
    pipeline_result = {
        "original_input": {"text": "大研生醫德國頂級魚油有合法登記嗎？"},
        "product_retrieval_stage": dict(original_stage),
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    assert pipeline_result["product_retrieval_stage"] == original_stage


def test_skipped_and_not_found_fallback_trigger_still_unchanged(monkeypatch):
    """既有行為不得退步：skipped／not_found 仍然照常觸發 fallback。"""
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    for status in ("skipped", "not_found"):
        called["count"] = 0
        pipeline_result = {
            "original_input": {"text": "大研生醫德國頂級魚油有合法登記嗎？"},
            "product_retrieval_stage": {
                "status": status,
                "source": None,
                "product": None,
                "attempted_sources": [],
                "query": {"brand_name": None, "product_name": None},
            },
        }
        main._attach_registration_fallback_retrieval(pipeline_result)
        assert called["count"] == 1


def test_found_stage_not_retried_even_though_unavailable_now_also_triggers(monkeypatch):
    """既有行為不得退步：status == "found" 仍然不得被 fallback 重跑覆蓋。"""
    called = {"count": 0}

    def fake_run_product_retrieval(**kwargs):
        called["count"] += 1
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": []}

    monkeypatch.setattr(main, "run_product_retrieval", fake_run_product_retrieval)

    original_stage = {
        "status": "found",
        "source": "tfda",
        "product": {"product_name": "德國頂級魚油", "license_no": "衛部健食字第X0001號"},
        "attempted_sources": ["tfda"],
        "query": {"brand_name": "大研生醫", "product_name": "德國頂級魚油"},
    }
    pipeline_result = {
        "original_input": {"text": "大研生醫德國頂級魚油有合法登記嗎？"},
        "product_retrieval_stage": dict(original_stage),
    }

    main._attach_registration_fallback_retrieval(pipeline_result)

    assert called["count"] == 0
    assert pipeline_result["product_retrieval_stage"] == original_stage


# ---------------------------------------------------------------------------
# 測項 6：user_profile_repository 不受影響——本次修正完全不涉及
#         public.user_safety_profiles，SUPABASE_URL／SUPABASE_SERVICE_ROLE_KEY
#         不得被刪除或全域停用。
# ---------------------------------------------------------------------------


def test_user_profile_repository_unaffected_by_product_retrieval_fix():
    import inspect

    import user_profile_repository as profile_repo

    # 模組仍可正常匯入、仍具備既有的核心函式，且完全不引用
    # research_pipeline／product_retrieval 相關模組（兩者職責互不相涉）。
    assert hasattr(profile_repo, "get_profile")
    assert hasattr(profile_repo, "_get_client")

    source = inspect.getsource(profile_repo)
    assert "run_product_retrieval" not in source
    assert "research_pipeline" not in source


def test_env_example_still_declares_supabase_credentials():
    env_example = (BASE_DIR.parent / ".env.example").read_text(encoding="utf-8")
    assert "SUPABASE_URL" in env_example
    assert "SUPABASE_SERVICE_ROLE_KEY" in env_example
