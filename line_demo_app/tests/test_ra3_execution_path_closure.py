"""RA-3 — Execution Path Closure.

上一輪（RA-2 Completion Pass）大量 tests PASS，但真實 LINE 仍重複出現
相同問題，因為那些測試只驗證新增的 helper 函式本身，沒有驗證真正的
production execution path（webhook orchestration／callback）。本檔案針對
ticket 定位出的五個 root cause，逐一驗證真正的執行路徑：

A. interaction context pair detection（見 knowledge_retrieval/tests/
   test_ra3_interaction_context_pairing.py，透過 production entrypoint）
B. image domain gate + visible receipt timing（本檔案，透過真實 /callback
   webhook orchestration，不只測 _resolve_image_domain_state()）
C. safety_query primary presentation
D. claim_analysis_query primary presentation
E. interaction detail information gain
"""

import sys
import time
from pathlib import Path
from types import SimpleNamespace

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import main
import templates
import report_agent


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()


def _push_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda user_id, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _reply_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _post_image_event(monkeypatch, user_id="u1", message_id="msg1"):
    from fastapi.testclient import TestClient

    event = SimpleNamespace(
        type="message", reply_token="tok1",
        source=SimpleNamespace(user_id=user_id),
        message=SimpleNamespace(type="image", id=message_id),
    )
    monkeypatch.setattr(main.parser, "parse", lambda body, sig: [event])
    client = TestClient(main.app)
    response = client.post("/callback", content=b"{}", headers={"X-Line-Signature": "sig"})
    assert response.status_code == 200


def _fail_if_called(name):
    def _inner(*args, **kwargs):
        raise AssertionError(f"{name} should not be called for a non-domain image")
    return _inner


# ---------------------------------------------------------------------------
# CASE IMAGE-A — IKEA / ADILS leg: GENERAL_NON_HEALTH_PRODUCT。
# ---------------------------------------------------------------------------


def test_case_image_a_ikea_product_gets_no_collection_flex_and_no_retrieval(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "IKEA ADILS leg"},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "IKEA", "product_name": "ADILS leg",
                    "ingredients": [], "active_or_key_ingredients": [], "usage": None, "warnings": [],
                },
                "entities": {"products": ["ADILS leg"], "brands": ["IKEA"]},
                "claims": [],
            },
        },
    )
    monkeypatch.setattr(main, "run_product_retrieval", _fail_if_called("run_product_retrieval"))

    _post_image_event(monkeypatch)

    # 立即回覆不得宣稱「已收到產品照片」等。
    assert len(reply_sent) == 1
    assert reply_sent[0] == ("text", main.MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT)
    assert "已收到" not in reply_sent[0][1] or "產品" not in reply_sent[0][1]

    # 背景 domain 分類完成後（TestClient 會同步跑完 BackgroundTasks）：
    # 沒有可分析 item，bundle 應該已經被安全清理。
    assert pmb.get_active_bundle_for_owner("u1") is None
    assert push_sent == [("text", main.MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT)]


# ---------------------------------------------------------------------------
# CASE IMAGE-B — 美甲／風景（無 OCR 文字）：clearly_non_product。
# ---------------------------------------------------------------------------


def test_case_image_b_no_text_scenery_photo_with_visual_hint_excluded(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {
                "tool_name": "image_tool",
                "tool_result": {
                    "visual_domain_hint": {"domain": "clearly_non_product", "reason": "畫面是美甲照片"},
                },
                "analysis_text": "",
            },
            "combined_semantic_result": {
                "label_information": {}, "entities": {}, "claims": [],
            },
        },
    )
    monkeypatch.setattr(main, "run_product_retrieval", _fail_if_called("run_product_retrieval"))

    _post_image_event(monkeypatch)

    assert reply_sent == [("text", main.MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT)]
    assert pmb.get_active_bundle_for_owner("u1") is None
    assert push_sent == [("text", main.MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT)]


def test_case_image_b_no_text_no_hint_stays_uncertain_bundle_preserved(monkeypatch):
    """沒有 visual_domain_hint 可用、也沒有文字時，必須保守回傳
    uncertain，不得武斷排除（可能是 OCR 失敗的真正產品照片）。"""
    push_sent = _push_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
            "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []},
        },
    )
    _reply_capture(monkeypatch)
    _post_image_event(monkeypatch)

    bundle = pmb.get_active_bundle_for_owner("u1")
    assert bundle is not None
    assert len(bundle["items"]) == 1
    # 這張圖片仍會被 fill 成 ready（保守保留），所以除了 uncertain 提示，
    # 既有的「已整理完成」ready 通知（Round B.2.1 Task 4）也會照常觸發；
    # 這裡只驗證 uncertain 提示確實有出現，不要求是唯一一則推播。
    assert ("text", main.MULTIMODAL_UNCERTAIN_DOMAIN_TEXT) in push_sent


# ---------------------------------------------------------------------------
# CASE IMAGE-C — 正常保健食品：進 Pending Bundle，出 collection Flex。
# ---------------------------------------------------------------------------


def test_case_image_c_normal_supplement_image_gets_collection_flex(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "營養標示 成分：魚油"},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "測試品牌", "product_name": "測試魚油",
                    "active_or_key_ingredients": ["魚油"],
                },
                "entities": {"ingredients": ["魚油"]}, "claims": [],
            },
        },
    )

    _post_image_event(monkeypatch)

    assert reply_sent == [("text", main.MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT)]
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert bundle is not None
    assert len(bundle["items"]) == 1
    assert bundle["items"][0]["processing_status"] == "ready"
    assert push_sent
    assert push_sent[0][0] == "flex"
    assert "已收到第 1 張照片" in str(push_sent[0])


# ---------------------------------------------------------------------------
# CASE IMAGE-D — 第一張正常產品，第二張明顯無關：不進 merge，第一張保留。
# ---------------------------------------------------------------------------


def test_case_image_d_valid_product_then_unrelated_image_excluded(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _reply_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)

    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "營養標示 成分：魚油"},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "測試品牌", "product_name": "測試魚油",
                    "active_or_key_ingredients": ["魚油"],
                },
                "entities": {"ingredients": ["魚油"]}, "claims": [],
            },
        },
    )
    _post_image_event(monkeypatch, message_id="msg1")
    bundle_after_first = pmb.get_active_bundle_for_owner("u1")
    assert bundle_after_first is not None
    assert len(bundle_after_first["items"]) == 1

    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {
                "tool_name": "image_tool",
                "tool_result": {"visual_domain_hint": {"domain": "clearly_non_product", "reason": "風景照片"}},
                "analysis_text": "",
            },
            "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []},
        },
    )
    push_sent.clear()
    _post_image_event(monkeypatch, message_id="msg2")

    bundle_after_second = pmb.get_active_bundle_for_owner("u1")
    assert bundle_after_second is not None
    assert bundle_after_second["bundle_id"] == bundle_after_first["bundle_id"]
    # 第一張仍然保留、有效；第二張被排除、不計入分析 item。
    ready_items = [item for item in bundle_after_second["items"] if item.get("processing_status") == "ready"]
    excluded_items = [
        item for item in bundle_after_second["items"] if item.get("processing_status") == "excluded_non_domain"
    ]
    assert len(ready_items) == 1
    assert len(excluded_items) == 1
    assert ("text", main.MULTIMODAL_NON_DOMAIN_EXTRA_IMAGE_TEXT) in push_sent
    merged = main.multimodal_merge.merge_bundle_items(bundle_after_second)
    assert merged["identity_conflict_level"] != "hard"
    assert merged.get("brand_name") or merged.get("merged_identity") or "測試魚油" in str(merged)


# ---------------------------------------------------------------------------
# CASE IMAGE-E — 兩張都是真正不同保健食品：既有 hard conflict 保留。
# ---------------------------------------------------------------------------


def test_case_image_e_two_real_supplements_hard_conflict_preserved(monkeypatch):
    push_sent = _push_capture(monkeypatch)
    _reply_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)

    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "營養標示 成分：魚油"},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "配方時代", "product_name": "85%高濃度頂級魚油",
                    "active_or_key_ingredients": ["魚油"],
                },
                "entities": {"ingredients": ["魚油"]}, "claims": [],
            },
        },
    )
    _post_image_event(monkeypatch, message_id="msg1")

    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "營養標示 成分：山楂萃取物"},
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "維滿商品", "product_name": "SINSTON-GPH Cap",
                    "active_or_key_ingredients": ["山楂萃取物"],
                },
                "entities": {"ingredients": ["山楂萃取物"]}, "claims": [],
            },
        },
    )
    push_sent.clear()
    _post_image_event(monkeypatch, message_id="msg2")

    bundle = pmb.get_active_bundle_for_owner("u1")
    assert bundle is not None
    merged = main.multimodal_merge.merge_bundle_items(bundle)
    assert merged["identity_conflict_level"] == "hard"


# ---------------------------------------------------------------------------
# C. safety_query Primary Presentation。
# ---------------------------------------------------------------------------


def test_c_safety_query_no_longer_uses_risk_report_flex():
    assert main.REPORT_BUILDERS["safety_query"][1].__name__ == "build_safety_query_flex"
    assert main.REPORT_BUILDERS["safety_query"][1].__name__ != "build_risk_report_flex"


def test_c_safety_insufficient_evidence_is_compact_not_giant_report():
    pipeline_result = {
        "pipeline": {"input_type": "text"}, "original_input": {"text": "這個安全嗎"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": [], "label_information": {}, "entities": {},
        }}},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = main.generate_safety_query_report(pipeline_result)
    flex = main.build_safety_query_flex(report)
    text = str(flex)
    assert "本次重點" not in text
    assert "AI 分析摘要" not in text
    assert "法規" not in text
    # Body 只有：結論、原因（若有）、下一步、按鈕，不是完整風險報告。
    body_contents = flex["body"]["contents"]
    assert len(body_contents) <= 6


def test_c_safety_medium_claim_risk_without_evidence_never_says_can_use_with_caution(monkeypatch):
    pipeline_result = {
        "pipeline": {"input_type": "text"}, "original_input": {"text": "這個安全嗎"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": [
                {
                    "claim_text": "有助於增強免疫力", "claim_category": "health_benefit",
                    "certainty_level": "moderate", "possible_red_flags": [],
                }
            ],
            "label_information": {}, "entities": {},
        }}},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = main.generate_safety_query_report(pipeline_result)
    flex = main.build_safety_query_flex(report)
    text = str(flex)
    for forbidden in ["可斟酌使用", "可以安心使用", "低風險可以吃", "放心食用"]:
        assert forbidden not in text


# ---------------------------------------------------------------------------
# D. claim_analysis_query Primary Presentation。
# ---------------------------------------------------------------------------


def test_d_claim_analysis_no_longer_uses_risk_report_flex():
    assert main.REPORT_BUILDERS["claim_analysis_query"][1].__name__ == "build_claim_analysis_flex"
    assert main.REPORT_BUILDERS["claim_analysis_query"][1].__name__ != "build_risk_report_flex"


def test_d_claim_query_first_answer_directly_discusses_claims():
    pipeline_result = {
        "pipeline": {"input_type": "text"}, "original_input": {"text": "這個真的有效嗎"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": [
                {
                    "claim_text": "可以增強免疫力", "claim_category": "health_benefit",
                    "certainty_level": "moderate", "possible_red_flags": [],
                }
            ],
            "label_information": {}, "entities": {},
        }}},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = main.generate_claim_analysis_report(pipeline_result)
    flex = main.build_claim_analysis_flex(report)
    text = str(flex)
    assert "宣稱" in text
    assert report["claim_views"]
    assert report["claim_views"][0]["claim_text"] == "可以增強免疫力"


def test_d_claim_primary_max_three_claims():
    claims = [
        {
            "claim_text": f"宣稱{i}", "claim_category": "health_benefit",
            "certainty_level": "moderate", "possible_red_flags": [],
        }
        for i in range(5)
    ]
    pipeline_result = {
        "pipeline": {"input_type": "text"}, "original_input": {"text": "這個真的有效嗎"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": claims, "label_information": {}, "entities": {},
        }}},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = main.generate_claim_analysis_report(pipeline_result)
    assert len(report["claim_views"]) <= 3
    assert report["claim_overflow_count"] == 2


# ---------------------------------------------------------------------------
# E. Interaction Detail Information Gain。
# ---------------------------------------------------------------------------


def test_e_interaction_primary_is_compact():
    report = {
        "conclusion_emoji": "🔴", "conclusion_text": "不建議直接一起使用。",
        "interaction_warnings": [
            {
                "subject": "魚油", "object": "紅麴", "severity": "high",
                "reason_mechanism": "也具有抗凝血效果", "symptoms": "可能增加出血風險",
            }
        ],
        "knowledge_status": "partial", "recommendations": ["請問過醫師或藥師"],
    }
    flex = main.build_interaction_flex(report)
    text = str(flex)
    assert "抗凝血" not in text  # reason_mechanism 不在 Primary，只在 Detail
    assert "可能增加出血風險" in text  # symptoms 仍在 Primary


def test_e_interaction_detail_contains_reason_mechanism_symptoms_and_boundary():
    context = {
        "interaction_warnings": [
            {
                "subject": "魚油", "object": "紅麴", "severity": "high",
                "reason_mechanism": "也具有抗凝血效果", "symptoms": "可能增加出血風險",
            }
        ],
        "knowledge_disclaimer": "", "source_summary": ["系統整理的交互作用資料集"],
    }
    view = report_agent.build_interaction_detail_view(context)
    flex = main.build_interaction_detail_flex(view)
    text = str(flex)
    assert "也具有抗凝血效果" in text
    assert "可能增加出血風險" in text
    assert "目前資料不足以判斷個別劑量差異或實際發生機率" in text
    assert "local_health_interaction_csv" not in text


def test_e_detail_information_gain_differs_materially_from_primary():
    interaction_warnings = [
        {
            "subject": "魚油", "object": "紅麴", "severity": "high",
            "reason_mechanism": "也具有抗凝血效果", "symptoms": "可能增加出血風險",
        }
    ]
    primary_flex = main.build_interaction_flex(
        {"conclusion_emoji": "🔴", "conclusion_text": "不建議直接一起使用。", "interaction_warnings": interaction_warnings}
    )
    detail_view = report_agent.build_interaction_detail_view(
        {"interaction_warnings": interaction_warnings, "source_summary": []}
    )
    detail_flex = main.build_interaction_detail_flex(detail_view)
    assert "也具有抗凝血效果" in str(detail_flex)
    assert "也具有抗凝血效果" not in str(primary_flex)


def test_e_no_extra_detail_evidence_hides_button():
    """只有 1 筆 interaction_warning、且 reason_mechanism 是空的時，Detail
    比 Primary 沒有任何新增，不該顯示「查看判斷依據」按鈕。"""
    interaction_warnings = [
        {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "", "symptoms": "可能增加出血風險"}
    ]
    buttons = templates._interaction_extension_buttons("fake-id", interaction_warnings)
    assert buttons is None


def test_e_meaningful_detail_shows_single_merged_button():
    interaction_warnings = [
        {
            "subject": "魚油", "object": "紅麴", "severity": "high",
            "reason_mechanism": "也具有抗凝血效果", "symptoms": "可能增加出血風險",
        }
    ]
    buttons = templates._interaction_extension_buttons("fake-id", interaction_warnings)
    assert buttons is not None
    assert len(buttons) == 1
    assert "查看判斷依據" in str(buttons)
