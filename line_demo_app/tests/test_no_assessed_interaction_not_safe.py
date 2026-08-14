"""P0 迴歸測試：「沒有成立風險 ≠ 可以安心食用」。

真實案例：「我沒有吃紅麴，只吃魚油」——interaction context 已正確判定為
product_only／negated_user_items=["紅麴"]／assessed_interactions=0，但
generate_demo_report() 的 risk_level 仍算出 "low"，導致 conclusion_text
輸出「建議可以安心食用」這種肯定安全的措辭，與「本次沒有成立需要評估的
搭配情境」這個事實不符。

核心安全原則：
  no assessed interaction ≠ safe
  low system risk ≠ safe to consume
  product_only ≠ personal safety assessment
  not found ≠ safe

這裡驗證新增的一般性 conclusion guard（product_only／uncertain 或
interaction_risk_scope=="informational"，且沒有 assessed interaction 時，
risk_level=="low" 不得輸出安心食用類措辭），並確認 pair_query／
confirmed_co_use（有 assessed interaction）不受影響。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from report_agent import (
    generate_demo_report,
    INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_TEXT,
)
from templates import build_risk_report_flex


_BANNED_SAFE_PHRASES = ["安心食用", "放心食用", "確認安全"]


def _assessed_interaction_item():
    return {
        "subject": "魚油",
        "predicate": "Contraindication_Supplement",
        "object": "紅麴",
        "interaction_category": "supplement",
        "reason_mechanism": "也具有抗凝血效果",
        "symptoms": "可能增加出血風險",
        "match_type": "exact",
        "source": "local_health_interaction_csv",
        "severity": "high",
    }


def _pipeline_result_negation():
    """真實案例：「我沒有吃紅麴，只吃魚油」——interaction_checker.py 已正確
    判定 negated_user_items=["紅麴"]，potential_interactions 查得到魚油 x 紅麴
    這筆資料（僅供 informational 參考），但 assessed_interactions 必須是空的。
    """
    raw_text = "我沒有吃紅麴，只吃魚油"
    item = _assessed_interaction_item()
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    # 真實語意萃取通常會把使用者這句陳述本身也抽成一筆良性的
                    # general_promotion claim（見上一輪除錯過程），這裡的
                    # fixture 沿用同樣的形狀，讓 risk_level 跟真實案例一樣
                    # 落在 "low"（而不是 claims 完全空白時的 "unknown"）。
                    "claims": [
                        {
                            "claim_text": raw_text,
                            "claim_category": "general_promotion",
                            "certainty_level": "unclear",
                            "possible_red_flags": ["none"],
                        }
                    ],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["紅麴", "魚油"]},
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
                "query": {"subjects": ["紅麴", "魚油"], "objects": [], "raw_text": raw_text},
                "interaction_results": [item],
                "potential_interactions": [item],
                "assessed_interactions": [],
                "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [],
                "confirmed_user_items": [],
                "negated_user_items": ["紅麴"],
                "requested_pair_items": [],
            },
            "error": None,
        },
    }


def _pipeline_result_plain_product_only():
    """完全沒有否定語句、也沒有第二項成分的一般 product_only 情境（例如
    「魚油有什麼注意事項」），用來確認 guard 是通用邏輯，不是只對否定語句
    生效——只要符合 product_only／informational 且沒有 assessed interaction
    的條件，都必須套用同一套中性文案。
    """
    raw_text = "魚油有什麼注意事項"
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {
                            "claim_text": raw_text,
                            "claim_category": "general_promotion",
                            "certainty_level": "unclear",
                            "possible_red_flags": ["none"],
                        }
                    ],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": ["魚油"]},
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
            "status": "not_found",
            "result": {
                "query": {"subjects": ["魚油"], "objects": [], "raw_text": raw_text},
                "interaction_results": [],
                "potential_interactions": [],
                "assessed_interactions": [],
                "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [],
                "confirmed_user_items": [],
                "negated_user_items": [],
                "requested_pair_items": [],
            },
            "error": None,
        },
    }


def _pipeline_result_with_assessed(interaction_context_status: str):
    raw_text = (
        "我現在有吃魚油和紅麴，需要注意什麼？"
        if interaction_context_status == "confirmed_co_use"
        else "如果以後想吃紅麴跟魚油呢？"
    )
    item = _assessed_interaction_item()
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
                "requested_pair_items": [] if interaction_context_status == "confirmed_co_use" else ["紅麴", "魚油"],
            },
            "error": None,
        },
    }


# ---------------------------------------------------------------------------
# 測項 1：negation → 不得宣稱安心食用
# ---------------------------------------------------------------------------


def test_negation_with_no_assessed_interaction_does_not_claim_safe():
    pipeline_result = _pipeline_result_negation()
    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "low"
    for forbidden in _BANNED_SAFE_PHRASES:
        assert forbidden not in report["conclusion_text"]
        assert forbidden not in report["ai_summary"]

    flex = build_risk_report_flex(report)
    flex_text = json.dumps(flex, ensure_ascii=False)
    for forbidden in _BANNED_SAFE_PHRASES:
        assert forbidden not in flex_text

    # negated_user_items／assessed_interactions 本身（上一輪已修正的行為）
    # 不得被本輪 wording 修正影響。
    kr_result = pipeline_result["knowledge_retrieval_stage"]["result"]
    assert kr_result["negated_user_items"] == ["紅麴"]
    assert kr_result["assessed_interactions"] == []


# ---------------------------------------------------------------------------
# 測項 2：一般 product_only + risk_level=low + 無 assessed interaction
#         → 不得產生安全結論（不是只針對否定語句 hardcode）
# ---------------------------------------------------------------------------


def test_plain_product_only_low_risk_no_assessed_interaction_does_not_claim_safe():
    pipeline_result = _pipeline_result_plain_product_only()
    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "low"
    assert report["conclusion_text"] == INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_TEXT
    for forbidden in _BANNED_SAFE_PHRASES:
        assert forbidden not in report["conclusion_text"]
        assert forbidden not in report["ai_summary"]


# ---------------------------------------------------------------------------
# 測項 3／4：pair_query／confirmed_co_use（有 assessed interaction）不得 regression
# ---------------------------------------------------------------------------


def test_pair_query_with_known_interaction_not_regressed():
    pipeline_result = _pipeline_result_with_assessed("pair_query")
    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    for forbidden in _BANNED_SAFE_PHRASES:
        assert forbidden not in report["conclusion_text"]
    assert report["conclusion_text"] != INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_TEXT
    assert "搭配" in report["conclusion_text"]


def test_confirmed_co_use_with_known_interaction_not_regressed():
    pipeline_result = _pipeline_result_with_assessed("confirmed_co_use")
    report = generate_demo_report(pipeline_result)

    assert report["risk_level"] == "high"
    for forbidden in _BANNED_SAFE_PHRASES:
        assert forbidden not in report["conclusion_text"]
    assert report["conclusion_text"] != INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_TEXT
