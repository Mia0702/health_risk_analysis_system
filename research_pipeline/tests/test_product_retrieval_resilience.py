"""P0 迴歸測試：單一 Product Retrieval 來源（目前是 Supabase）發生錯誤
（例如資料表不存在，PGRST205）不得讓整條 research pipeline crash。

唯讀盤點已確認的單點故障：research_pipeline_service.py::run_research_pipeline()
第一次呼叫 run_product_retrieval() 原本沒有局部 try/except，例外會直接逃出，
被最外層 handler 接住並誤標成與實際失敗環節無關的 "text_tool" 階段。
"""

import src.research_pipeline_service as service


def _stub_text_bridge(monkeypatch):
    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        "text",
        (
            lambda text: {"content": {"text": text}},
            lambda result: result["content"]["text"],
            "text",
        ),
    )


def _stub_semantic_extraction_success(monkeypatch):
    """模擬語意萃取成功，辨識出品牌與產品名稱（對應真實案例：
    「大研生醫德國頂級魚油有合法登記嗎？」→ brand=大研生醫, product=德國頂級魚油）。
    """
    monkeypatch.setattr(
        service,
        "run_semantic_extraction",
        lambda text, source_tool, source_type: {
            "extracted_information": {
                "claims": [],
                "label_information": {"product_name": "德國頂級魚油", "brand_name": "大研生醫"},
            }
        },
    )


class _FakePGRST205Error(Exception):
    """模擬真實遇到的 Supabase PostgrestAPIError（資料表不存在，PGRST205）。"""


def _raise_pgrst205(brand_name, product_name):
    raise _FakePGRST205Error(
        "{'message': \"Could not find the table 'public.info_health_food' in the schema cache\", "
        "'code': 'PGRST205', 'hint': None, 'details': None}"
    )


# ---------------------------------------------------------------------------
# 測項 1：PGRST205 during product retrieval → run_research_pipeline 不 crash
# ---------------------------------------------------------------------------


def test_pgrst205_during_product_retrieval_does_not_crash_pipeline(monkeypatch):
    _stub_text_bridge(monkeypatch)
    _stub_semantic_extraction_success(monkeypatch)
    monkeypatch.setattr(service, "run_product_retrieval", _raise_pgrst205)

    result = service.run_research_pipeline(
        input_type="text",
        text="大研生醫德國頂級魚油有合法登記嗎？",
        include_knowledge_retrieval=False,
        save_outputs=False,
    )

    # 整條 pipeline 必須仍然是成功狀態，不得因為單一 Product Retrieval 來源
    # 發生錯誤就整條失敗。
    assert result["status"] == "success"
    assert "error" not in result or result.get("error") is None


# ---------------------------------------------------------------------------
# 測項 2：semantic extraction success + product retrieval unavailable
#         → extracted brand/product 仍存在
# ---------------------------------------------------------------------------


def test_semantic_extraction_preserved_when_product_retrieval_unavailable(monkeypatch):
    _stub_text_bridge(monkeypatch)
    _stub_semantic_extraction_success(monkeypatch)
    monkeypatch.setattr(service, "run_product_retrieval", _raise_pgrst205)

    result = service.run_research_pipeline(
        input_type="text",
        text="大研生醫德國頂級魚油有合法登記嗎？",
        include_knowledge_retrieval=False,
        save_outputs=False,
    )

    label_info = result["semantic_extraction_stage"]["semantic_result"]["extracted_information"][
        "label_information"
    ]
    assert label_info["brand_name"] == "大研生醫"
    assert label_info["product_name"] == "德國頂級魚油"


def test_product_retrieval_stage_shape_on_source_error(monkeypatch):
    """product_retrieval_stage 降級後的 shape：沿用既有 schema 的 "unavailable"
    狀態（下游 report_agent.py／templates.py 已經知道怎麼處理），並附上
    error_category 供除錯／未來分類使用，不得遺失 query 內容。
    """
    _stub_text_bridge(monkeypatch)
    _stub_semantic_extraction_success(monkeypatch)
    monkeypatch.setattr(service, "run_product_retrieval", _raise_pgrst205)

    result = service.run_research_pipeline(
        input_type="text",
        text="大研生醫德國頂級魚油有合法登記嗎？",
        include_knowledge_retrieval=False,
        save_outputs=False,
    )

    stage = result["product_retrieval_stage"]
    assert stage["status"] == "unavailable"
    assert stage["error_category"] == "product_source_unavailable"
    assert stage["query"] == {"brand_name": "大研生醫", "product_name": "德國頂級魚油"}
    assert stage["product"] is None
    assert "PGRST205" not in stage["message"]


# ---------------------------------------------------------------------------
# 測項 5：product source unavailable → 不顯示文字分析失敗訊息（不得誤標
#         成 text_tool failure，整體 status 必須是 success 而不是 failed）
# ---------------------------------------------------------------------------


def test_product_source_error_does_not_produce_pipeline_failure(monkeypatch):
    _stub_text_bridge(monkeypatch)
    _stub_semantic_extraction_success(monkeypatch)
    monkeypatch.setattr(service, "run_product_retrieval", _raise_pgrst205)

    result = service.run_research_pipeline(
        input_type="text",
        text="大研生醫德國頂級魚油有合法登記嗎？",
        include_knowledge_retrieval=False,
        save_outputs=False,
    )

    # 不得出現 build_pipeline_failed_payload() 產生的 stage="text_tool" 錯誤標記
    # （那是本次 P0 修正前的錯誤行為：把 Product Retrieval 的例外誤標成
    # text_tool failure）。
    assert result["status"] != "failed"
    assert "error" not in result or result.get("error") is None


def test_unrelated_semantic_extraction_failure_still_fails_pipeline(monkeypatch):
    """對照組：真正的語意萃取失敗仍然必須讓 pipeline 回報失敗，確認這次修正
    只局限在 Product Retrieval 這一段，沒有把其他真正的錯誤也一併吞掉。
    """
    _stub_text_bridge(monkeypatch)

    def _raise_semantic_error(text, source_tool, source_type):
        raise RuntimeError("semantic extraction blew up")

    monkeypatch.setattr(service, "run_semantic_extraction", _raise_semantic_error)

    product_retrieval_called = {"count": 0}

    def _should_not_be_called(**kwargs):
        product_retrieval_called["count"] += 1
        return {"status": "skipped"}

    monkeypatch.setattr(service, "run_product_retrieval", _should_not_be_called)

    result = service.run_research_pipeline(
        input_type="text",
        text="任意文字",
        include_knowledge_retrieval=False,
        save_outputs=False,
    )

    assert result["status"] == "failed"
    assert product_retrieval_called["count"] == 0
