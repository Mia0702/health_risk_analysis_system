import copy
import sys
from pathlib import Path

LINE_APP_DIR = Path(__file__).resolve().parents[1]
if str(LINE_APP_DIR) not in sys.path:
    sys.path.insert(0, str(LINE_APP_DIR))

import main
from report_agent import RAG_NO_EVIDENCE_REPLY, build_rag_evidence_text


def _pipeline(rag):
    return {
        "status": "success",
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "question"},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {"rag_evidence": rag},
            "error": None,
        },
        "product_retrieval_stage": {"status": "not_found"},
    }


def _evidence(identifier, title, text):
    return {
        "document_id": identifier,
        "document_title": title,
        "chunk_text": text,
        "similarity": 0.8,
        "source_type": "journal_summary",
        "source_url": f"https://example.test/{identifier}",
        "source_identifier": identifier,
        "country_code": "US",
        "review_status": "approved",
        "visibility": "private",
        "is_synthetic": False,
    }


def test_report_agent_formats_evidence_safety_and_provenance():
    pipeline = _pipeline({
        "status": "available",
        "evidence": [_evidence("PMID:10838651", "Calcium paper", "Calcium reduced absorption.")],
    })
    text = build_rag_evidence_text(pipeline, {})
    assert "Calcium reduced absorption" in text
    assert "安全提醒" in text
    assert "Calcium paper" in text
    assert "https://example.test/PMID:10838651" in text
    assert "PMID:10838651" in text


def test_report_agent_safely_refuses_no_evidence():
    pipeline = _pipeline({"status": "no_evidence", "evidence": []})
    assert build_rag_evidence_text(pipeline, {}) == RAG_NO_EVIDENCE_REPLY


def test_mock_line_text_flow_for_four_questions(monkeypatch):
    cases = {
        "鈣會影響 levothyroxine 的吸收嗎？": _evidence(
            "PMID:10838651", "Calcium and levothyroxine", "鈣會降低 levothyroxine 的吸收。"
        ),
        "Omega-3 可以降低三酸甘油脂嗎？": _evidence(
            "PMID:31422671", "Omega-3 and triglycerides", "處方 Omega-3 可降低三酸甘油脂。"
        ),
        "台灣健康食品許可證的有效期限多久？": _evidence(
            "健康食品管理法第7、8、9條", "健康食品許可證有效期限", "許可證有效期限為五年。"
        ),
    }
    pushed = []
    include_flags = []

    def fake_analyze(question, include_knowledge_retrieval=None):
        include_flags.append(include_knowledge_retrieval)
        evidence = cases.get(question)
        rag = (
            {"status": "available", "evidence": [copy.deepcopy(evidence)]}
            if evidence
            else {"status": "no_evidence", "evidence": []}
        )
        result = _pipeline(rag)
        result["original_input"]["text"] = question
        return result

    monkeypatch.setattr(main, "analyze_user_text_or_link", fake_analyze)
    monkeypatch.setattr(main, "_fetch_user_profile_context", lambda user_id: {})
    monkeypatch.setattr(main, "push_text", lambda user_id, text: pushed.append((user_id, text)))

    questions_and_intents = [
        ("鈣會影響 levothyroxine 的吸收嗎？", "general"),
        ("Omega-3 可以降低三酸甘油脂嗎？", "general"),
        ("台灣健康食品許可證的有效期限多久？", "registration_query"),
        ("銀杏可以治療阿茲海默症嗎？", "general"),
    ]
    for question, intent in questions_and_intents:
        main._run_text_analysis_and_push("mock-user", question, intent)

    assert include_flags == [True, True, False, True]
    assert len(pushed) == 4
    assert "PMID:10838651" in pushed[0][1]
    assert "PMID:31422671" in pushed[1][1]
    assert "健康食品管理法第7、8、9條" in pushed[2][1]
    assert pushed[3][1] == RAG_NO_EVIDENCE_REPLY
    assert all("安全" in text or "醫療" in text for _, text in pushed)
