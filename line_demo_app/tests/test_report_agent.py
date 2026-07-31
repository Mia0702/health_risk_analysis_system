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
    assert any("疾病治療" in item for item in report["risk_signals"])
    # 全面繁體中文：報告本體不可再出現英文標題/欄位文字。
    assert report["title"] == "保健食品風險分析報告"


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
    assert report["risk_signals"] == ["本次擷取到的內容中，未偵測到明顯的宣稱風險特徵。"]
    # 資料不足時要明確告知使用者，而不是直接顯示 Unknown。
    assert "資訊不足" in report["risk_reason"]
    assert "Unknown" not in report["product_name"]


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
