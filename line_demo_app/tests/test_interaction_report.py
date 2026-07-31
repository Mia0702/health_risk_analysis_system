"""迴歸測試：generate_interaction_report() 不可以把「只比對到成分、沒有比對到
藥物」的資料當成交互作用證據呈現，且查無雙重匹配證據時要顯示規則要求的固定文字，
並保留實際使用的 evidence ingredient／drug term 供除錯（規則 6）。
"""

from line_demo_app.report_agent import generate_interaction_report

NO_EVIDENCE_MESSAGE = (
    "目前資料庫未找到可直接確認的交互作用紀錄，不代表一定沒有風險，請向醫師或藥師確認。"
)


def _pipeline_result(query: dict, interaction_results: list[dict], status: str = "partial") -> dict:
    return {
        "knowledge_retrieval_stage": {
            "status": status,
            "result": {
                "query": query,
                "interaction_results": interaction_results,
            },
        }
    }


def test_subject_only_matches_without_drug_object_are_discarded():
    """query.objects 是空的時候（沒有辨識到任何藥物／食物／保健品類別），
    即使 knowledge_retrieval_stage 底層仍回傳了成分比對到的資料（例如魚油 x 紅麴），
    最終報告也不可以呈現這些「只比對到成分」的資料當成交互作用證據。
    """
    pipeline_result = _pipeline_result(
        query={"subjects": ["魚油"], "objects": [], "predicates": ["Contraindication_Supplement"]},
        interaction_results=[
            {
                "subject": "魚油",
                "predicate": "Contraindication_Supplement",
                "object": "紅麴",
                "severity": "high",
                "reason_mechanism": "也具有抗凝血效果",
            }
        ],
    )

    report = generate_interaction_report(pipeline_result)

    assert report["interaction_warnings"] == []
    assert report["has_warnings"] is False
    assert report["conclusion_text"] == NO_EVIDENCE_MESSAGE
    assert report["ai_summary"] == NO_EVIDENCE_MESSAGE
    assert "紅麴" not in " ".join(str(v) for v in report.values() if isinstance(v, str))


def test_dual_match_evidence_is_shown_when_object_matches():
    """query.objects 有正確辨識出藥物（例如抗凝血劑），且 interaction_results
    也確實是同一批雙重匹配後的資料時，應該正常顯示風險。
    """
    pipeline_result = _pipeline_result(
        query={"subjects": ["魚油"], "objects": ["抗凝血劑"], "predicates": ["Contraindication_Drug"]},
        interaction_results=[
            {
                "subject": "魚油",
                "predicate": "Contraindication_Drug",
                "object": "抗凝血劑",
                "severity": "medium",
                "reason_mechanism": "可能影響凝血效果",
            }
        ],
    )

    report = generate_interaction_report(pipeline_result)

    assert report["has_warnings"] is True
    assert len(report["interaction_warnings"]) == 1
    assert report["interaction_warnings"][0]["object"] == "抗凝血劑"
    assert "偵測到可能的交互作用" in report["conclusion_text"]


def test_no_evidence_at_all_shows_required_fallback_message():
    """objects 有值，但完全沒有查到任何雙重匹配結果時，一樣要顯示規則 5 的固定文字。"""
    pipeline_result = _pipeline_result(
        query={"subjects": ["魚油"], "objects": ["降血脂藥"], "predicates": ["Contraindication_Drug"]},
        interaction_results=[],
        status="not_found",
    )

    report = generate_interaction_report(pipeline_result)

    assert report["interaction_warnings"] == []
    assert report["conclusion_text"] == NO_EVIDENCE_MESSAGE
    assert report["ai_summary"] == NO_EVIDENCE_MESSAGE


def test_report_preserves_evidence_ingredient_and_drug_terms_for_debugging():
    """規則 6：最終 report 必須保留實際使用的 evidence ingredient 與 drug term。"""
    pipeline_result = _pipeline_result(
        query={"subjects": ["紅麴"], "objects": ["降血脂藥"], "predicates": ["Contraindication_Drug"]},
        interaction_results=[
            {
                "subject": "紅麴",
                "predicate": "Contraindication_Drug",
                "object": "Statin類降血脂西藥",
                "severity": "medium",
                "reason_mechanism": "成分相似並用可能導致劑量過高",
            }
        ],
    )

    report = generate_interaction_report(pipeline_result)

    assert report["evidence_ingredient_terms"] == ["紅麴"]
    assert report["evidence_drug_terms"] == ["降血脂藥"]
