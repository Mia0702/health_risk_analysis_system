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
                        "claim_text": "這個方法可以治療糖尿病。",
                    },
                }
            ]
        }
    }

    report = generate_demo_report(pipeline_result)
    assert report["risk_level"] == "high"
    assert any("疑似疾病治療" in item for item in report["risk_signals"])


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
    assert report["risk_signals"] == ["未偵測到足夠可分析宣稱"]
