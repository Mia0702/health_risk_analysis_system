"""P0 迴歸測試（Task D）：interaction-driven report 不得誤用「宣稱分析」文案。

真實案例：「我現在有吃魚油和紅麴，需要注意什麼？」（intent 判成 general，
走 generate_demo_report()／build_risk_report_flex()）與「如果以後想吃魚油跟
紅麴呢？」（同樣走 general）本次都是純粹由交互作用資料（assessed_interactions）
驅動 risk_level，使用者完全沒有提供任何廣告或產品功效宣稱，畫面卻出現
「宣稱內容風險偏高」「宣稱分析」「誇大宣稱」「廣告宣稱」「肯定程度」等
與實際輸入內容不符的文案，這裡驗證修正後不再出現。

同時確認既有 claim_analysis_query／一般誇大宣稱案例（真的有 claim 訊號）
不受影響，文案維持原樣。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from report_agent import generate_demo_report
from templates import build_risk_report_flex


_FORBIDDEN_CLAIM_WORDING = ["宣稱內容風險偏高", "誇大宣稱", "宣稱分析", "廣告宣稱", "肯定程度"]


def _assessed_interaction_item(severity="high"):
    return {
        "subject": "魚油",
        "predicate": "Contraindication_Supplement",
        "object": "紅麴",
        "interaction_category": "supplement",
        "reason_mechanism": "也具有抗凝血效果",
        "symptoms": "可能增加出血風險",
        "match_type": "exact",
        "source": "local_health_interaction_csv",
        "severity": severity,
    }


def _pipeline_result_interaction_driven(
    raw_text: str,
    interaction_context_status: str,
    severity: str = "high",
) -> dict:
    item = _assessed_interaction_item(severity)
    confirmed = [item] if interaction_context_status == "confirmed_co_use" else []
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["魚油", "紅麴"]},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": [],
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "partial",
            "result": {
                "query": {"subjects": ["魚油", "紅麴"], "objects": [], "raw_text": raw_text},
                "interaction_results": [item],
                "potential_interactions": [item],
                "assessed_interactions": [item],
                "confirmed_interactions": confirmed,
                "interaction_context_status": interaction_context_status,
                "interaction_risk_scope": "personal" if interaction_context_status == "confirmed_co_use" else "combination",
                "user_mentioned_items": ["魚油", "紅麴"],
                "confirmed_user_items": ["魚油", "紅麴"] if interaction_context_status == "confirmed_co_use" else [],
                "negated_user_items": [],
                "requested_pair_items": [] if interaction_context_status == "confirmed_co_use" else ["魚油", "紅麴"],
            },
            "error": None,
        },
    }


def test_confirmed_co_use_report_does_not_use_claim_wording():
    """測項：confirmed_co_use 由交互作用驅動時，不得出現宣稱分析相關文案。"""
    pipeline_result = _pipeline_result_interaction_driven(
        "我現在有吃魚油和紅麴，需要注意什麼？", "confirmed_co_use"
    )
    report = generate_demo_report(pipeline_result)

    assert report["is_interaction_driven"] is True
    assert report["risk_level"] == "high"
    for forbidden in _FORBIDDEN_CLAIM_WORDING:
        assert forbidden not in report["conclusion_text"]
        assert forbidden not in report["ai_summary"]
        assert forbidden not in report["suggestion"]

    flex = build_risk_report_flex(report)
    flex_text = json.dumps(flex, ensure_ascii=False)
    for forbidden in _FORBIDDEN_CLAIM_WORDING:
        assert forbidden not in flex_text


def test_hypothetical_pair_report_does_not_use_claim_wording_and_not_safe():
    """測項：pair_query（hypothetical）由交互作用驅動時，同樣不得出現宣稱
    分析文案，也不得顯示「建議可以安心食用」。
    """
    pipeline_result = _pipeline_result_interaction_driven(
        "如果以後想吃魚油跟紅麴呢？", "pair_query"
    )
    report = generate_demo_report(pipeline_result)

    assert report["is_interaction_driven"] is True
    assert report["risk_level"] == "high"
    for forbidden in _FORBIDDEN_CLAIM_WORDING:
        assert forbidden not in report["conclusion_text"]
        assert forbidden not in report["ai_summary"]
    assert "建議可以安心食用" not in report["conclusion_text"]
    # 條件式語氣：不得聲稱使用者目前正在同時使用。
    assert "您已經正在同時使用" not in report["ai_summary"]
    assert "您目前正在同時使用" not in report["ai_summary"]


def test_claim_driven_high_risk_report_wording_unchanged():
    """對照組：真正有 claim／誇大訊號時（既有 claim_analysis_query／一般誇大
    宣稱案例），既有「宣稱內容風險偏高」文案必須維持不變，確認本次修正
    沒有波及真正的宣稱風險分析。
    """
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "這個保健食品可以根治糖尿病，不用吃藥"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {
                            "claim_text": "這個保健食品可以根治糖尿病，不用吃藥",
                            "claim_category": "disease_treatment",
                            "certainty_level": "absolute",
                            "possible_red_flags": ["medical_treatment_claim"],
                        }
                    ],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {},
                }
            }
        },
        "product_retrieval_stage": {"status": "skipped", "source": None, "product": None, "attempted_sources": []},
    }

    report = generate_demo_report(pipeline_result)

    assert report["is_interaction_driven"] is False
    assert report["risk_level"] == "high"
    assert "宣稱內容風險偏高" in report["ai_summary"]
    assert report["conclusion_text"] == "建議謹慎評估，內容含有較高風險的宣稱或交互作用。"

    flex = build_risk_report_flex(report)
    flex_text = json.dumps(flex, ensure_ascii=False)
    assert "宣稱分析" in flex_text
