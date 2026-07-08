from line_demo_app.report_agent import generate_demo_report


def test_generate_demo_report_high_risk():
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
    assert any("Disease treatment" in item for item in report["risk_signals"])


def test_generate_demo_report_unknown_risk():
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
    assert report["risk_signals"] == ["No major claim risk signal was detected in the extracted content."]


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
                        "subject": "product_alpha",
                        "object": "drug_beta",
                        "severity": "high",
                        "reason_mechanism": "May increase bleeding risk.",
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
