from line_demo_app.report_agent import generate_demo_report


def test_generate_demo_report_high_risk_uses_chinese_values():
    pipeline_result = {
        "combined_semantic_result": {
            "combined_claims": [
                {
                    "source": "link_text",
                    "claim": {
                        "claim_category": "disease_treatment",
                        "possible_red_flags": ["medical_treatment_claim"],
                        "claim_text": "This product can cure chronic disease.",
                    },
                }
            ]
        }
    }

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    assert report["title"] == "保健食品風險分析"
    assert "風險較高" in report["summary"]
    assert any("疾病治療" in item for item in report["risk_signals"])
    assert "醫師或藥師" in report["suggestion"]


def test_generate_demo_report_unknown_risk_uses_chinese_default():
    pipeline_result = {
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": []
                }
            }
        }
    }

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "unknown"
    assert report["summary"] == "目前資訊不足，無法完整判斷風險。"
    assert report["risk_signals"] == ["目前未偵測到明顯高風險訊號，但不代表內容一定安全。"]


def test_knowledge_interaction_raises_risk_level():
    pipeline_result = {
        "semantic_extraction_stage": {
            "semantic_result": {"extracted_information": {"claims": []}}
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial",
            "result": {
                "interaction_results": [
                    {
                        "subject": "魚油",
                        "object": "抗凝血劑",
                        "severity": "high",
                        "reason_mechanism": "可能影響凝血效果",
                    }
                ]
            },
            "error": None,
        },
    }

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    assert report["knowledge_status"] == "partial"
    assert len(report["interaction_warnings"]) == 1
    assert any("交互作用" in item for item in report["risk_signals"])


def test_generate_demo_report_reads_knowledge_fallback_source():
    pipeline_result = {
        "semantic_extraction_stage": {
            "semantic_result": {"extracted_information": {"claims": []}}
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial",
            "result": {
                "fallback": {
                    "used": True,
                    "from": "neo4j",
                    "to": "local_csv",
                    "reason": "simulated outage",
                },
                "interaction_results": [],
            },
        },
    }

    report = generate_demo_report(pipeline_result)

    assert report["knowledge_source"] == "local_csv_fallback"


def test_report_agent_outputs_claim_keyword_warnings_and_raises_high():
    pipeline_result = {
        "semantic_extraction_stage": {
            "semantic_result": {"extracted_information": {"claims": []}}
        },
        "claim_detection_stage": {
            "enabled": True,
            "status": "found",
            "result": {
                "matches": [
                    {
                        "keyword": "根治",
                        "risk_level": "high",
                        "category": "疾病治療",
                        "reason": "涉及疾病治療宣稱",
                        "risk_weight": 40,
                    }
                ]
            },
        },
    }

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    assert report["claim_keyword_warnings"] == [
        {
            "keyword": "根治",
            "risk_level": "high",
            "category": "疾病治療",
            "reason": "涉及疾病治療宣稱",
            "risk_weight": 40,
        }
    ]
    assert any("可疑宣稱關鍵詞" in item for item in report["risk_signals"])


def test_claim_detection_not_found_does_not_make_report_safe():
    pipeline_result = {
        "semantic_extraction_stage": {
            "semantic_result": {"extracted_information": {"claims": []}}
        },
        "claim_detection_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {"matches": []},
        },
    }

    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "unknown"
    assert report["risk_level"] != "safe"
