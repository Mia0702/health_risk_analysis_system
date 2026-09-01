"""Release Acceptance Fix RA-2 — Final System Contract Stabilization.

真實 LINE 測試發現：單元測試雖大量通過，但跨 turn、跨產品、跨 multimodal
bundle 的狀態仍會互相污染，造成「單一案例看起來正常，但連續使用就出錯」。

本檔案依 RA-2 ticket Section 24 的驗收案例，逐一新增 TEST，隨每個 Section
的修正同步補上，不在一開始就寫死全部 22 條（避免在尚未修正對應行為前就
產生假陽性/假陰性）。每個 TEST 上方註明對應的 RA-2 Section 編號與根因。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()


# ---------------------------------------------------------------------------
# Section 2 — Context Isolation：目前訊息已明確給出兩個交互作用目標時，
# 不應該再把「上一個產品」的成分無條件聯集進來污染查詢範圍。
# ---------------------------------------------------------------------------


def test_section2_explicit_current_message_does_not_union_recent_context():
    context = {
        "product_name": "大研生醫魚油",
        "brand_name": "大研生醫",
        "label_ingredients": ["Omega-3", "魚油"],
        "label_active_ingredients": ["Omega-3", "魚油"],
    }
    scope = main.resolve_interaction_scope(["魚油", "紅麴"], context)
    assert scope["scope_source"] == main.SCOPE_SOURCE_EXPLICIT_CURRENT_MESSAGE
    assert set(scope["subjects"]) == {"魚油", "紅麴"}
    assert scope["objects"] == []


def test_section2_elliptical_followup_still_uses_recent_context_anchor():
    context = {
        "product_name": "大研生醫魚油",
        "brand_name": "大研生醫",
        "label_ingredients": ["Omega-3", "魚油"],
        "label_active_ingredients": ["Omega-3", "魚油"],
    }
    scope = main.resolve_interaction_scope(["紅麴"], context)
    assert scope["scope_source"] == main.SCOPE_SOURCE_RECENT_CONTEXT_COMPLETION
    assert set(scope["subjects"]) == {"Omega-3", "魚油"}
    assert scope["objects"] == ["紅麴"]


# ---------------------------------------------------------------------------
# Section 3 — Pair Canonicalization：由既有 interaction_checker.py 的
# cross_subject_candidates 機制已經正確處理順序不敏感，這裡只驗收正確
# 呼叫路徑（run_knowledge_retrieval）在兩種順序下都得到一致結果。
# ---------------------------------------------------------------------------


def test_section3_pair_order_independence_via_production_entrypoint():
    import researcher_agent

    def _semantic(subjects):
        return {
            "label_information": {"active_or_key_ingredients": []},
            "entities": {"ingredients": subjects, "products": [], "supplements": []},
            "claims": [],
            "evidence_mentions": [],
            "raw_content": {"text": "、".join(subjects) + "可以一起吃嗎"},
        }

    result_forward = researcher_agent.run_knowledge_retrieval(
        semantic_input=_semantic(["魚油", "紅麴"]), save_outputs=False
    )
    result_reverse = researcher_agent.run_knowledge_retrieval(
        semantic_input=_semantic(["紅麴", "魚油"]), save_outputs=False
    )
    status_forward = result_forward.get("interaction_context_status")
    status_reverse = result_reverse.get("interaction_context_status")
    assert status_forward == status_reverse == "pair_query"

    def _assessed_count(result):
        value = result.get("assessed_interactions", 0)
        return len(value) if isinstance(value, list) else value

    assert _assessed_count(result_forward) >= 1
    assert _assessed_count(result_reverse) >= 1


# ---------------------------------------------------------------------------
# Section 4 — Multimodal HARD_CONFLICT 禁止使用者覆蓋。既有的
# postback／flex 防線（HARD_CONFLICT_CONFIRM_DECLINE_TEXT、
# build_multimodal_hard_conflict_flex 不出現覆蓋按鈕）已經正確；本輪修正
# 的是分類本身的漏洞：當兩張圖片其中一張沒有抽到 active_ingredients
# （常見的 OCR／擷取落差）時，_classify_identity_conflict_level() 過去會
# 因為 both_have_ingredients=False 而直接落回 "soft"，讓使用者可以用
# 「是，同一產品」按鈕覆蓋一個真正的 hard conflict（例如 SUNTORY DHA/EPA
# vs Simply 夜酵素）。修正後：兩個 product identity 明確、彼此完全不相似
# 時，即使有一方沒有成分資料可以核對，也視為 hard，不再預設成 soft。
# ---------------------------------------------------------------------------


def test_section4_hard_conflict_when_one_side_missing_ingredients():
    result = multimodal_merge._classify_identity_conflict_level(
        product_conflict=True,
        product_candidate_values=["DHA & EPA", "夜酵素"],
        product_index_by_value={"DHA & EPA": 0, "夜酵素": 1},
        brand_conflict=False,
        identifiers_conflict=False,
        active_ingredients_by_index={0: {"DHA", "EPA"}},
    )
    assert result == "hard"


def test_section4_soft_preserved_when_both_sides_have_overlapping_ingredients():
    result = multimodal_merge._classify_identity_conflict_level(
        product_conflict=True,
        product_candidate_values=["特級魚油膠囊", "深海魚油精華"],
        product_index_by_value={"特級魚油膠囊": 0, "深海魚油精華": 1},
        brand_conflict=False,
        identifiers_conflict=False,
        active_ingredients_by_index={0: {"魚油"}, 1: {"魚油"}},
    )
    assert result != "hard"


def test_section4_suntory_vs_simply_full_merge_is_hard_and_blocks_override():
    merged = multimodal_merge.merge_bundle_items(
        {
            "items": [
                {
                    "input_type": "image",
                    "semantic_result": {},
                    "label_information": {
                        "brand_name": "SUNTORY", "product_name": "DHA&EPA+ノルウェーサバ",
                        "active_or_key_ingredients": ["DHA", "EPA"],
                    },
                    "entities": {}, "raw_analysis_text": "", "package_identifiers": [],
                },
                {
                    "input_type": "image",
                    "semantic_result": {},
                    "label_information": {
                        "brand_name": "Simply", "product_name": "夜酵素",
                        "active_or_key_ingredients": [],
                    },
                    "entities": {}, "raw_analysis_text": "", "package_identifiers": [],
                },
            ]
        },
        force_same_product=False,
    )
    assert merged["identity_conflict_level"] == "hard"

    merged_forced = multimodal_merge.merge_bundle_items(
        {
            "items": [
                {
                    "input_type": "image",
                    "semantic_result": {},
                    "label_information": {
                        "brand_name": "SUNTORY", "product_name": "DHA&EPA+ノルウェーサバ",
                        "active_or_key_ingredients": ["DHA", "EPA"],
                    },
                    "entities": {}, "raw_analysis_text": "", "package_identifiers": [],
                },
                {
                    "input_type": "image",
                    "semantic_result": {},
                    "label_information": {
                        "brand_name": "Simply", "product_name": "夜酵素",
                        "active_or_key_ingredients": [],
                    },
                    "entities": {}, "raw_analysis_text": "", "package_identifiers": [],
                },
            ]
        },
        force_same_product=True,
    )
    assert merged_forced["identity_conflict_level"] == "hard"
    assert merged_forced["merged_product_identity"] is None


# ---------------------------------------------------------------------------
# Section 6 — Foreign Regulatory Scope 必須先於台灣一般食品宣稱風險規則。
# 既有的 high-signal 豁免（Round B.2.9 Task F）只排除
# medical_treatment_claim／disease_treatment；本輪修正的是同一份規則沒有
# 涵蓋 medium bucket 的 health_benefit／disease_prevention claim_category
# ——這正是「指定医薬部外品」包裝上「整腸」「便秘改善」這類合法海外用語
# 最常被 GPT 標成的分類，過去仍會把 risk_level 拉到 medium。
# ---------------------------------------------------------------------------


def _foreign_health_benefit_pipeline_result():
    claim_text = "有助於改善消化不良、整腸"
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"text": claim_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {
                            "claim_text": claim_text,
                            "claim_category": "health_benefit",
                            "certainty_level": "moderate",
                            "possible_red_flags": [],
                        }
                    ],
                    "label_information": {"product_name": "強力わかもと", "brand_name": "わかもと製薬"},
                    "entities": {"products": ["強力わかもと"], "brands": ["わかもと製薬"]},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "not_found", "source": None, "product": None, "attempted_sources": [],
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {
                "query": {"subjects": [], "objects": [], "raw_text": claim_text},
                "interaction_results": [], "potential_interactions": [],
                "assessed_interactions": [], "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [], "confirmed_user_items": [],
                "negated_user_items": [], "requested_pair_items": [],
            },
            "error": None,
        },
        "multimodal_bundle_stage": {
            "foreign_product_evidence": {
                "classification": "指定医薬部外品",
                "jurisdiction": "japan",
                "evidence_source": "package_full_label",
                "verified_with_regulator": False,
            }
        },
    }


def test_section6_foreign_health_benefit_category_does_not_reach_medium():
    from report_agent import generate_demo_report

    report = generate_demo_report(_foreign_health_benefit_pipeline_result())
    assert report["risk_regulatory_scope"] == "foreign_regulated_product"
    assert report["risk_level"] not in ("medium", "high")


def test_section6_taiwan_food_health_benefit_category_still_medium():
    from report_agent import generate_demo_report

    pipeline_result = _foreign_health_benefit_pipeline_result()
    pipeline_result["multimodal_bundle_stage"] = {}
    report = generate_demo_report(pipeline_result)
    assert report["risk_regulatory_scope"] == "taiwan_food"
    assert report["risk_level"] == "medium"


# ---------------------------------------------------------------------------
# Section 7 — Expiry Date detection：純 deterministic 正規表示式掃描
# raw_analysis_text（跟既有 foreign_product_evidence 同一套原則），必須
# 正確區分 expiry_date／manufacture_date／LOT 批號，且不對未來日期或只有
# 製造日期的情況誤發過期警告。
# ---------------------------------------------------------------------------


def test_section7_past_expiry_date_detected_and_normalized():
    evidence = multimodal_merge._extract_expiry_date_evidence(
        [{"raw_analysis_text": "有效期限2023.5"}]
    )
    assert evidence["is_expired"] is True
    assert evidence["expiry_date_normalized"] == "2023-05"


def test_section7_future_expiry_date_not_flagged():
    evidence = multimodal_merge._extract_expiry_date_evidence(
        [{"raw_analysis_text": "有效期限2099.12"}]
    )
    assert evidence["is_expired"] is False


def test_section7_manufacture_date_only_does_not_trigger_expiry():
    evidence = multimodal_merge._extract_expiry_date_evidence(
        [{"raw_analysis_text": "製造日期2023.5"}]
    )
    assert evidence is None


def test_section7_lot_number_not_misparsed_as_date():
    evidence = multimodal_merge._extract_expiry_date_evidence(
        [{"raw_analysis_text": "製造番号 LOT2023051234567"}]
    )
    assert evidence is None


def test_section7_hard_conflict_bundle_drops_expiry_evidence():
    merged = multimodal_merge.merge_bundle_items(
        {
            "items": [
                {
                    "input_type": "image", "semantic_result": {},
                    "label_information": {
                        "brand_name": "SUNTORY", "product_name": "DHA&EPA",
                        "active_or_key_ingredients": ["DHA", "EPA"],
                    },
                    "entities": {}, "raw_analysis_text": "有效期限2023.5",
                    "package_identifiers": [],
                },
                {
                    "input_type": "image", "semantic_result": {},
                    "label_information": {
                        "brand_name": "Simply", "product_name": "夜酵素",
                        "active_or_key_ingredients": [],
                    },
                    "entities": {}, "raw_analysis_text": "", "package_identifiers": [],
                },
            ]
        },
        force_same_product=False,
    )
    assert merged["identity_conflict_level"] == "hard"
    assert merged["expiry_evidence"] is None


def test_section7_expired_product_flex_shows_warning_banner():
    import templates

    report = {
        "conclusion_emoji": "🟡", "conclusion_text": "查到相符的產品資料。",
        "product_identified": True, "brand_name": "測試品牌",
        "expiry_evidence": {
            "expiry_date_raw": "有效期限2023.5", "expiry_date_normalized": "2023-05",
            "is_expired": True, "manufacture_date_normalized": None,
        },
    }
    flex = templates.build_product_query_flex(report)
    text = str(flex)
    assert "已經過期" in text
    assert "2023-05" in text


def test_section7_non_expired_product_flex_has_no_warning_banner():
    import templates

    report = {
        "conclusion_emoji": "🟡", "conclusion_text": "查到相符的產品資料。",
        "product_identified": True, "brand_name": "測試品牌",
        "expiry_evidence": {
            "expiry_date_raw": "有效期限2099.12", "expiry_date_normalized": "2099-12",
            "is_expired": False, "manufacture_date_normalized": None,
        },
    }
    flex = templates.build_product_query_flex(report)
    text = str(flex)
    assert "已經過期" not in text


# ---------------------------------------------------------------------------
# Section 5 — Missing identity != conflicting identity。驗證確認：
# _resolve_product_identity()／_merge_identity_candidates() 在比對前就已經
# 用 _dedupe(values)（只保留有值的 candidate）過濾掉空值，所以「背面標示
# 沒有 product_name／brand_name，只有正面有」這種常見的正反面合照情境，
# 從一開始就不會產生 conflict candidate，本身已經正確——這裡只補上迴歸
# 測試鎖定這個既有正確行為，不需要修改 multimodal_merge.py。
# ---------------------------------------------------------------------------


def _bundle_identity(label_a: dict, label_b: dict) -> tuple:
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information=label_a,
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information=label_b,
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    merged = multimodal_merge.merge_bundle_items(bundle, force_same_product=False)
    return merged.get("identity_conflict_level"), merged.get("merged_product_identity")


def test_section5_back_label_missing_product_name_is_not_a_conflict():
    level, identity = _bundle_identity(
        {"brand_name": "海力", "product_name": "頂級魚油", "active_or_key_ingredients": ["Omega-3"]},
        {"brand_name": "海力", "product_name": None, "active_or_key_ingredients": ["Omega-3", "維生素E"]},
    )
    assert level == "none"
    assert identity == "頂級魚油"


def test_section5_back_label_missing_brand_name_is_not_a_conflict():
    level, identity = _bundle_identity(
        {"brand_name": "海力", "product_name": "頂級魚油", "active_or_key_ingredients": ["Omega-3"]},
        {"brand_name": None, "product_name": "頂級魚油", "active_or_key_ingredients": ["Omega-3", "維生素E"]},
    )
    assert level == "none"
    assert identity == "頂級魚油"


def test_section5_back_label_missing_both_brand_and_product_name_is_not_a_conflict():
    level, identity = _bundle_identity(
        {"brand_name": "海力", "product_name": "頂級魚油", "active_or_key_ingredients": ["Omega-3"]},
        {"brand_name": None, "product_name": None, "active_or_key_ingredients": ["Omega-3", "維生素E"]},
    )
    assert level == "none"
    assert identity == "頂級魚油"


# ---------------------------------------------------------------------------
# Section 8 — Product-name-only found 必須真的 STOP 在 Risk Analysis Agent
# 執行之前，不能只是主卡不顯示風險報告，背後仍然真的跑了一次
# generate_demo_report()。台糖精選魚油膠囊（health_food_permit，衛署健食
# 規字第000003號）找到官方登記時，不應該產生任何 risk_level（連隱藏在
# Analysis Context 裡也不行）。
# ---------------------------------------------------------------------------


def test_section8_product_query_found_does_not_invoke_risk_analysis_agent(monkeypatch):
    calls = []

    def _tracking_generate_demo_report(pipeline_result):
        calls.append(pipeline_result)
        return {"risk_level": "medium"}

    monkeypatch.setattr(main, "generate_demo_report", _tracking_generate_demo_report)

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "台糖精選魚油膠囊"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": "精選魚油膠囊", "brand_name": "台糖"},
                    "entities": {"products": ["精選魚油膠囊"], "brands": ["台糖"]},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "台糖精選魚油膠囊", "brand_name": "台糖",
                "record_type": "health_food_permit", "license_no": "衛署健食規字第000003號",
                "ingredients": ["魚油"],
            },
            "attempted_sources": ["supabase"],
        },
    }
    report = {"product_identified": True, "product_name": "台糖精選魚油膠囊", "brand_name": "台糖"}

    analysis_id = main._create_product_verification_analysis_context(
        pipeline_result, report, "product_query", "u1"
    )
    assert calls == []
    context = analysis_context.get_analysis_context(analysis_id, "u1")
    assert context is not None
    assert context.get("risk_level") is None


# ---------------------------------------------------------------------------
# Section 9 — Evidence Source Separation：「查看完整標示」必須要求真的有
# 照片／OCR 證據（input_type == "image"），純文字訊息即使 GPT 從使用者
# 輸入的句子裡帶出 ingredients／usage 之類欄位，也不能算是「有完整標示可
# 以查看」。
# ---------------------------------------------------------------------------


def _text_only_pipeline_result_with_label_info():
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "台糖精選魚油膠囊 含Omega-3 有效嗎"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {
                        "product_name": "精選魚油膠囊", "brand_name": "台糖",
                        "ingredients": ["Omega-3"], "usage": "每日1顆",
                    },
                    "entities": {"products": ["精選魚油膠囊"], "brands": ["台糖"]},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _image_pipeline_result_with_label_info():
    result = _text_only_pipeline_result_with_label_info()
    result["pipeline"] = {"input_type": "image"}
    return result


def test_section9_text_only_query_does_not_claim_full_label_evidence():
    from report_agent import generate_product_query_report

    report = generate_product_query_report(_text_only_pipeline_result_with_label_info())
    assert report["has_full_label_evidence"] is False


def test_section9_image_query_still_claims_full_label_evidence():
    from report_agent import generate_product_query_report

    report = generate_product_query_report(_image_pipeline_result_with_label_info())
    assert report["has_full_label_evidence"] is True


# ---------------------------------------------------------------------------
# Section 10 — Pending Bundle「傳錯了」必須是真正的取消指令，而不是被當成
# 補充說明存進 bundle；「好的」／「好」／「OK」單獨傳送時也不能被當成
# 補充說明。
# ---------------------------------------------------------------------------


def _reply_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    return sent


@pytest.mark.parametrize(
    "cancel_text",
    ["傳錯了", "我傳錯了", "圖片傳錯了", "照片傳錯了", "不是這張", "不是這個", "取消", "取消分析", "重來", "重新來", "不要分析這張"],
)
def test_section10_cancel_phrase_clears_bundle_and_does_not_append_question(monkeypatch, cancel_text):
    reply_sent = _reply_capture(monkeypatch)
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "大研生醫", "product_name": "魚油", "active_or_key_ingredients": ["Omega-3"]},
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    main._handle_multimodal_text_message("u1", cancel_text, bundle, "token", None)
    assert reply_sent == [main._MULTIMODAL_BUNDLE_CANCEL_TEXT]
    assert pmb.get_active_bundle_for_owner("u1") is None
    assert bundle["status"] == "cancelled"
    assert bundle["questions"] == []


def test_section10_cancel_phrase_does_not_trigger_start_requested_auto_start():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "大研生醫", "product_name": "魚油", "active_or_key_ingredients": ["Omega-3"]},
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    main._handle_multimodal_text_message("u1", "傳錯了", bundle, None, None)
    bundle["start_requested"] = True
    assert pmb.check_and_consume_auto_start(bundle) is False


@pytest.mark.parametrize("ack_text", ["好的", "好", "OK", "ok", "嗯嗯", "了解", "收到"])
def test_section10_bare_acknowledgement_not_stored_as_supplemental_text(monkeypatch, ack_text):
    reply_sent = _reply_capture(monkeypatch)
    bundle = pmb.create_bundle("u1")
    main._handle_multimodal_text_message("u1", ack_text, bundle, "token", None)
    assert reply_sent == [main._MULTIMODAL_BARE_ACKNOWLEDGEMENT_TEXT]
    assert bundle.get("supplemental_texts") in (None, [])


def test_section10_substantive_text_still_recorded_as_question():
    bundle = pmb.create_bundle("u1")
    main._handle_multimodal_text_message("u1", "這個有登記嗎", bundle, None, None)
    assert len(bundle.get("questions") or []) == 1


# ---------------------------------------------------------------------------
# Section 12 — Bundle Start/Postback 必須是 idempotent。既有的
# pending_multimodal_bundle.request_start_analysis()（per-owner lock ＋
# atomic status transition，only one caller sees "collecting"）已經正確
# 處理雙擊 Start／重複 webhook 的情境——這裡只補上迴歸測試鎖定這個既有
# 正確行為，不需要修改 pending_multimodal_bundle.py／main.py。
# ---------------------------------------------------------------------------


class _FakeBackgroundTasksSec12:
    def __init__(self):
        self.tasks = []

    def add_task(self, fn, *args, **kwargs):
        self.tasks.append((getattr(fn, "__name__", fn), args, kwargs))


def test_section12_double_click_start_only_finalizes_once(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "X", "product_name": "Y", "active_or_key_ingredients": []},
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    bt1 = _FakeBackgroundTasksSec12()
    bt2 = _FakeBackgroundTasksSec12()
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok1", bt1)
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok2", bt2)
    assert len(bt1.tasks) == 1
    assert bt1.tasks[0][0] == "_finalize_multimodal_bundle_and_push"
    assert bt2.tasks == []
    assert reply_sent[1] == main.MULTIMODAL_BUNDLE_EXPIRED_MESSAGE


# ---------------------------------------------------------------------------
# Section 14 — Risk Level/Reason consistency invariant：generate_demo_report()
# 的 risk_level 完全由 has_high_signal／has_medium_signal 這兩個布林值
# 決定，而這兩個布林值本身完全由 all_flags／claim_categories／
# matched_high_keywords／matched_medium_keywords 算出——結構上 risk_level
# 不可能在完全沒有這些訊號時被設成 medium／high。這裡補上迴歸測試鎖定
# 這個既有不變量：純粹的成分含量陳述（沒有 claimed_effect、沒有紅旗、
# 不含誇大關鍵字）不會被單獨判成 medium。
# ---------------------------------------------------------------------------


def test_section14_plain_nutrient_content_claim_does_not_trigger_medium():
    from report_agent import generate_demo_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "每份含 DHA 300mg，添加維生素E"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {
                            "claim_text": "每份含 DHA 300mg，添加維生素E",
                            "claim_category": "general_promotion",
                            "certainty_level": "moderate",
                            "possible_red_flags": [],
                        }
                    ],
                    "label_information": {"product_name": "測試魚油", "brand_name": "測試品牌"},
                    "entities": {"products": ["測試魚油"], "brands": ["測試品牌"]},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert report["risk_level"] not in ("medium", "high")


def test_section14_risk_level_never_medium_or_high_without_any_signal():
    """結構不變量：has_high_signal／has_medium_signal 皆為 False 時，
    risk_level 不可能是 medium／high——直接驗證計分函式本身的邏輯關係，
    不依賴任何特定輸入範例。"""
    from report_agent import generate_demo_report

    for claim_category in ["general_promotion", "unknown", "performance_enhancement", "beauty_or_antiaging"]:
        pipeline_result = {
            "pipeline": {"input_type": "text"},
            "original_input": {"text": "一般敘述文字"},
            "semantic_extraction_stage": {
                "semantic_result": {
                    "extracted_information": {
                        "claims": [
                            {
                                "claim_text": "一般敘述文字",
                                "claim_category": claim_category,
                                "certainty_level": "weak",
                                "possible_red_flags": [],
                            }
                        ],
                        "label_information": {},
                        "entities": {},
                    }
                }
            },
            "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        }
        report = generate_demo_report(pipeline_result)
        assert report["risk_level"] not in ("medium", "high"), claim_category


# ---------------------------------------------------------------------------
# Section 13 — Interaction Query Term Contract（RA-2 Completion Pass 新增）。
# query_builder.py::build_knowledge_query() 過去會把 label_information.
# ingredients（包裝完整原料表，可能有上百項賦形劑／載體／色素／香料）無
# 條件聯集進 subjects；修正後只有在完全沒有 curated signal（active_or_
# key_ingredients／entities.ingredients／entities.products 皆空）時才
# bounded fallback，且先排除明顯的 presentation-only 類別詞。
# ---------------------------------------------------------------------------


def _load_query_builder_module():
    """避免跟 research_pipeline/link_tool 等其他子專案自己的 bare `config`
    package 名稱衝突（main.py／researcher_agent.py 早就把 research_
    pipeline 的 config 快取進 sys.modules['config']，導致 query_builder.py
    內部的 `from config.entity_aliases import ENTITY_ALIASES` 解析到錯的
    套件）——這是既有已知的跨專案模組命名陷阱，見
    researcher_agent.py::_load_research_pipeline_service() 的同類作法。
    這裡暫時移除衝突的 sys.modules['config']／['config.entity_aliases']
    快取、把 knowledge_retrieval 目錄插到 sys.path 最前面完成載入後，再
    完整還原，不影響同一個 test process 裡其他測試檔案原本依賴的
    research_pipeline config。
    """
    import importlib.util

    module_name = "_ra2_query_builder_under_test"
    if module_name in sys.modules:
        return sys.modules[module_name]

    kr_dir = str(BASE_DIR.parent / "knowledge_retrieval")
    saved_path = list(sys.path)
    saved_config_modules = {
        key: sys.modules[key] for key in list(sys.modules) if key == "config" or key.startswith("config.")
    }
    for key in saved_config_modules:
        del sys.modules[key]
    sys.path.insert(0, kr_dir)
    try:
        file_path = Path(kr_dir) / "src" / "query_builder.py"
        spec = importlib.util.spec_from_file_location(module_name, file_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[module_name] = module
        return module
    finally:
        sys.path[:] = saved_path
        for key in list(sys.modules):
            if key == "config" or key.startswith("config."):
                del sys.modules[key]
        sys.modules.update(saved_config_modules)


def _build_query(label_information=None, entities=None):
    query_builder = _load_query_builder_module()
    return query_builder.build_knowledge_query(
        {
            "label_information": label_information or {},
            "entities": entities or {},
            "claims": [],
            "raw_text": "",
        }
    )


def test_section13_curated_active_ingredients_exclude_full_raw_list():
    query = _build_query(
        label_information={
            "active_or_key_ingredients": ["魚油"],
            "ingredients": ["魚油", "微晶纖維素", "硬脂酸鎂", "食用色素", "明膠"],
        }
    )
    assert query["subjects"] == ["魚油"]
    assert "微晶纖維素" not in query["subjects"]
    assert "硬脂酸鎂" not in query["subjects"]


def test_section13_huge_raw_ingredient_list_is_bounded_when_no_curated_signal():
    huge_list = [f"成分{i}" for i in range(50)]
    query = _build_query(label_information={"ingredients": huge_list})
    query_builder = _load_query_builder_module()

    assert len(query["subjects"]) <= query_builder.MAX_RAW_INGREDIENT_FALLBACK_TERMS
    assert len(query["interaction_terms_excluded_bounded"]) > 0


def test_section13_excipient_terms_excluded_from_bounded_fallback():
    query = _build_query(
        label_information={"ingredients": ["紅麴", "微晶纖維素", "硬脂酸鎂", "食用色素", "明膠", "香料"]}
    )
    assert "紅麴" in query["subjects"]
    for excipient in ["微晶纖維素", "硬脂酸鎂", "食用色素", "明膠", "香料"]:
        assert excipient not in query["subjects"]
        assert excipient in query["interaction_terms_excluded_excipient"]


def test_section13_explicit_pair_from_entities_not_bounded():
    query = _build_query(entities={"ingredients": ["魚油", "紅麴"]})
    assert set(query["subjects"]) == {"魚油", "紅麴"}


def test_section13_fresh_pair_query_via_production_entrypoint_scoped(monkeypatch):
    import researcher_agent

    huge_ingredients = ["紅麴", "魚油"] + [f"賦形劑{i}" for i in range(30)]
    semantic_input = {
        "label_information": {"active_or_key_ingredients": [], "ingredients": huge_ingredients},
        "entities": {"ingredients": ["魚油", "紅麴"], "products": [], "supplements": []},
        "claims": [],
        "evidence_mentions": [],
        "raw_content": {"text": "魚油和紅麴可以一起吃嗎"},
    }
    result = researcher_agent.run_knowledge_retrieval(semantic_input=semantic_input, save_outputs=False)
    query_meta = result.get("query") or {}
    assert set(query_meta.get("subjects") or []) == {"魚油", "紅麴"}
    assert result.get("interaction_context_status") == "pair_query"


def test_section13_no_interaction_found_coverage_note_not_overclaiming():
    from report_agent import generate_interaction_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "這個安全嗎"},
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {
                "query": {
                    "subjects": ["維生素C"],
                    "objects": [],
                    "raw_text": "這個安全嗎",
                    "interaction_terms_checked": ["維生素C"],
                    "interaction_terms_excluded_excipient": ["微晶纖維素"],
                    "interaction_terms_excluded_bounded": [],
                },
                "interaction_results": [], "potential_interactions": [],
                "assessed_interactions": [], "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [], "confirmed_user_items": [],
                "negated_user_items": [], "requested_pair_items": [],
            },
            "error": None,
        },
    }
    report = generate_interaction_report(pipeline_result)
    assert "沒有交互作用" not in report["conclusion_text"]
    assert "不代表所有原料都已被完整評估" in report["conclusion_text"]


# ---------------------------------------------------------------------------
# Section 11 — 非產品首圖處理。
#
# RA-3 Section 3 更新：舊版 _classify_image_domain_signal()／三態分類
# （product_domain／uncertain／clearly_non_domain）已被 RA-3 的
# _resolve_image_domain_state() 四態分類取代（見 main.py 模組層級說明：
# 「有品牌/品名」不再單獨等同「食品/保健食品」，改成 supplement_or_food／
# general_non_health_product／clearly_non_product／uncertain）。以下測試
# 更新為呼叫新函式、驗證新的正確行為（intentional behavior change：舊版
# test_section11_label_information_signal_is_product_domain 原本預期單靠
# product_name 就判成 product_domain，這正是 RA-3 稽核出的錯誤行為，新
# 版改為驗證同樣輸入現在正確判成 general_non_health_product）。
# ---------------------------------------------------------------------------


def test_section11_empty_ocr_text_is_uncertain_not_non_domain():
    result = main._resolve_image_domain_state({}, {}, "")
    assert result == main.IMAGE_DOMAIN_UNCERTAIN


def test_section11_short_ocr_text_is_uncertain():
    result = main._resolve_image_domain_state({}, {}, "abc")
    assert result == main.IMAGE_DOMAIN_UNCERTAIN


def test_section11_substantial_text_with_no_product_signal_is_clearly_non_domain():
    result = main._resolve_image_domain_state(
        {}, {}, "今天天氣真好，跟朋友出去玩，拍了好多風景照片留念真的很開心"
    )
    assert result == main.IMAGE_DOMAIN_CLEARLY_NON_PRODUCT


def test_section11_bare_identity_without_food_evidence_is_general_non_health_product():
    """RA-3 修正：單靠 product_name／brand_name，沒有食品/保健食品證據，
    不再判成 product_domain／supplement_or_food（IKEA 案例的根因）。"""
    result = main._resolve_image_domain_state(
        {"product_name": "魚油膠囊"}, {}, ""
    )
    assert result == main.IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT


def test_section11_keyword_signal_in_raw_text_is_supplement_or_food():
    result = main._resolve_image_domain_state(
        {}, {}, "營養標示 每份含量 保存期限 許可證字號"
    )
    assert result == main.IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD


def test_section11_finalize_with_only_non_domain_image_does_not_run_retrieval(monkeypatch):
    push_sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: push_sent.append(text))
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: push_sent.append("FLEX_SHOULD_NOT_BE_SENT"))

    def _fail_if_called(*args, **kwargs):
        raise AssertionError("Product/Interaction retrieval should not run for clearly non-domain image")

    monkeypatch.setattr(main, "_push_pipeline_report_with_intent", _fail_if_called)

    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={}, entities={},
        raw_analysis_text="今天天氣真好，跟朋友出去玩，拍了好多風景照片留念真的很開心",
        package_identifiers=[],
    )
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert push_sent == [main.MULTIMODAL_NON_DOMAIN_IMAGE_MESSAGE]


def test_section11_finalize_with_mixed_domain_images_still_analyzes(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda user_id, alt, flex: sent.append(("flex", alt)))
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={}, entities={},
        raw_analysis_text="今天天氣真好，跟朋友出去玩，拍了好多風景照片留念真的很開心",
        package_identifiers=[],
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"product_name": "魚油膠囊", "brand_name": "測試品牌"},
        entities={}, raw_analysis_text="營養標示 每份含量", package_identifiers=[],
    )
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert sent, "mixed bundle should still push some analysis result"
    assert ("text", main.MULTIMODAL_NON_DOMAIN_IMAGE_MESSAGE) not in sent


# ---------------------------------------------------------------------------
# Section 15 — Usage Evidence 完整複核（RA-2 Completion Pass）。既有
# _merge_usage_evidence() 的 serving_size_text／maximum_limit_text／
# has_recommended_dosage 三個結構化欄位已經正確區分四種案例；這裡鎖定
# CASE A-D 的實際使用者回答內容，並補上 CASE A（recommended + maximum 同時
# 存在）原本沒有明確分開說明的缺口。
# ---------------------------------------------------------------------------


def test_section15_case_a_recommended_and_maximum_both_separated(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    context = {
        "label_usage": "每日建議2顆，一日請勿超過4顆。",
        "usage_serving_size_text": None,
        "usage_maximum_limit_text": "一日請勿超過4顆",
        "usage_has_recommended_dosage": True,
    }
    main._handle_follow_up_usage("tok", context)
    text = sent[0]
    assert "2顆" in text
    assert "4顆" in text
    assert "不是建議每天要吃到這個量" in text


def test_section15_case_b_serving_and_maximum_no_recommended(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    context = {
        "label_usage": "每一份量4顆，一日請勿超過4顆。",
        "usage_serving_size_text": "每一份量4顆",
        "usage_maximum_limit_text": "一日請勿超過4顆",
        "usage_has_recommended_dosage": False,
    }
    main._handle_follow_up_usage("tok", context)
    text = sent[0]
    assert "為一份" in text
    assert "不會把每份量直接當成建議量" in text


def test_section15_case_c_maximum_only(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    context = {
        "label_usage": "一日請勿超過4顆",
        "usage_serving_size_text": None,
        "usage_maximum_limit_text": "一日請勿超過4顆",
        "usage_has_recommended_dosage": False,
    }
    main._handle_follow_up_usage("tok", context)
    text = sent[0]
    assert "這是攝取上限，不是建議每天吃到這個數量" in text


def test_section15_case_d_no_reliable_usage_is_short(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    context = {
        "label_usage": None, "usage_serving_size_text": None,
        "usage_maximum_limit_text": None, "usage_has_recommended_dosage": False,
    }
    main._handle_follow_up_usage("tok", context)
    text = sent[0]
    assert len(text) < 60


def test_section15_missing_usage_on_one_photo_is_not_conflict():
    result = multimodal_merge._merge_usage_evidence(
        [{"source_index": 0, "text": ""}, {"source_index": 1, "text": "每日建議2顆"}]
    )
    assert result["usage_conflict"] is False
    assert result["usage"] == "每日建議2顆"


def test_section15_serving_and_maximum_same_value_not_conflict():
    result = multimodal_merge._merge_usage_evidence(
        [{"source_index": 0, "text": "每一份量4顆，一日請勿超過4顆"}]
    )
    assert result["usage_conflict"] is False


# ---------------------------------------------------------------------------
# Section 16 — Net Content / Daily Reference Quantity 複核（RA-2 Completion
# Pass）。只在明確比對到「N單位（...日量...）」格式時才拆分，一般案例
# （60錠／30粒／0.7g×30錠／每包裝含30份）維持既有行為完全不變。
# ---------------------------------------------------------------------------


def test_section16_daily_reference_quantity_separated_from_package_net_count():
    result = multimodal_merge._parse_net_content_daily_reference("27錠（成人1日量）中，內容量1000錠")
    assert result["daily_reference_quantity"] == "27錠（成人1日量）"
    assert result["package_net_count"] == "內容量1000錠"


@pytest.mark.parametrize("normal_case", ["60錠", "30粒", "0.7g×30錠", "每包裝含30份"])
def test_section16_normal_cases_unaffected(normal_case):
    result = multimodal_merge._parse_net_content_daily_reference(normal_case)
    assert result["daily_reference_quantity"] is None
    assert result["package_net_count"] == normal_case


def test_section16_merge_bundle_items_exposes_daily_reference_fields():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={
            "brand_name": "測試品牌", "product_name": "測試錠劑",
            "net_content": "27錠（成人1日量）中，內容量1000錠",
        },
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    merged = multimodal_merge.merge_bundle_items(bundle, force_same_product=False)
    assert merged["daily_reference_quantity"] == "27錠（成人1日量）"
    assert merged["package_net_count"] == "內容量1000錠"
    assert merged["net_content"] == "27錠（成人1日量）中，內容量1000錠"


# ---------------------------------------------------------------------------
# Retrieval Error != Not Found（RA-2 Completion Pass 條列項 16）。查證確認
# research_pipeline_service.py 的 run_product_retrieval() 呼叫已有 try/except
# 把連線錯誤降級為 status="unavailable"（不是 "not_found"），
# report_agent.py::_describe_product_retrieval() 也已經對兩種狀態給出不同
# 措辭——這裡補上端到端迴歸測試鎖定既有正確行為，不需要修改程式碼。
# ---------------------------------------------------------------------------


def test_retrieval_unavailable_produces_distinct_honest_wording_not_not_found():
    from report_agent import generate_product_query_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "測試品牌測試產品"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": "測試產品", "brand_name": "測試品牌"},
                    "entities": {"products": ["測試產品"], "brands": ["測試品牌"]},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "unavailable", "source": None, "product": None,
            "query": {"brand_name": "測試品牌", "product_name": "測試產品"},
            "attempted_sources": ["supabase(error)"],
            "message": "產品資料來源本次發生錯誤，暫時無法查證官方產品資料庫；語意萃取結果不受影響。",
            "error_category": "product_source_unavailable",
        },
    }
    report = generate_product_query_report(pipeline_result)
    note = report.get("note") or ""
    assert "無法連線查詢" in note or "無法連線" in note
    assert "查無" not in note
    assert "未收錄" not in note


# ---------------------------------------------------------------------------
# Section 18 — Global Insufficient Contract（RA-2 Completion Pass）。零證據
# 文字查詢（沒有具體產品身分、沒有可辨識的宣稱內容）過去會落到
# REPORT_BUILDERS["general"]（generate_demo_report()／build_risk_report_
# flex()），對完全沒有證據的輸入產生一張看似完整、實際上全是佔位文字的
# 風險報告 Flex 卡——不是誠實的短文字。修正後改回覆 compact 純文字，且不
# 影響「這句話本身有明確 claims 可以分析」的既有 Risk Analysis 行為。
# ---------------------------------------------------------------------------


def _zero_evidence_pipeline_result(text: str, claims=None):
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": claims or [],
                    "label_information": {},
                    "entities": {},
                }
            }
        },
        "product_retrieval_stage": {"status": "skipped", "source": None, "product": None, "attempted_sources": []},
    }


def test_section18_zero_evidence_text_gets_compact_plain_text():
    kind, payload = main._build_outgoing_message(
        _zero_evidence_pipeline_result("這個東西好嗎"), "general", None
    )
    assert kind == "text"
    assert payload == main.INSUFFICIENT_EVIDENCE_ZERO_TEXT
    assert len(payload) <= 120


def test_section18_zero_evidence_text_does_not_use_full_risk_flex():
    kind, payload = main._build_outgoing_message(
        _zero_evidence_pipeline_result("這個東西好嗎"), "general", None
    )
    assert kind != "flex"


def test_section18_claim_bearing_text_without_identity_still_runs_risk_analysis():
    pipeline_result = _zero_evidence_pipeline_result(
        "這個保健品可以治療癌症",
        claims=[
            {
                "claim_text": "這個保健品可以治療癌症", "claim_category": "disease_treatment",
                "certainty_level": "absolute", "possible_red_flags": ["medical_treatment_claim"],
            }
        ],
    )
    result = main._build_outgoing_message(pipeline_result, "general", None)
    kind = result[0]
    assert not (kind == "text" and result[1] == main.INSUFFICIENT_EVIDENCE_ZERO_TEXT)


# ---------------------------------------------------------------------------
# Section 19 — Correction／Workflow Commands（RA-2 Completion Pass）。沒有
# Pending Bundle、但有 Recent Analysis Context 時，「不是這個／搞錯了／
# 重來」只清 recent pointer，不刪 Analysis Context 本體；純粹的
# acknowledgement（好的／謝謝）不應該被 _handle_follow_up_question() 當成
# 可執行的 follow-up 處理掉（讓外層既有的 non-actionable conversation
# guard 接手，不建立新的語意分析）。
# ---------------------------------------------------------------------------


@pytest.fixture
def _clean_recent_analysis():
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    yield
    main.RECENT_ANALYSIS_BY_OWNER.clear()


@pytest.mark.parametrize("correction_text", ["不是這個", "搞錯了", "重來", "傳錯了", "算了"])
def test_section19_workflow_correction_clears_pointer_not_context(
    monkeypatch, _clean_recent_analysis, correction_text
):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(text))
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1", intent="product_query", product_name="A產品", brand_name="A牌",
    )
    main._set_recent_analysis("u1", analysis_id)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", correction_text, "tok", None, context)
    assert handled is True
    assert sent == [main.WORKFLOW_CORRECTION_RESET_TEXT]
    assert main._get_recent_analysis_context("u1") is None
    assert analysis_context.get_analysis_context(analysis_id, "u1") is not None


@pytest.mark.parametrize("ack_text", ["謝謝", "好的", "了解", "知道了"])
def test_section19_bare_acknowledgement_not_treated_as_follow_up(_clean_recent_analysis, ack_text):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1", intent="product_query", product_name="A產品", brand_name="A牌",
    )
    main._set_recent_analysis("u1", analysis_id)
    context = main._get_recent_analysis_context("u1")
    handled = main._handle_follow_up_question("u1", ack_text, "tok", None, context)
    assert handled is False


def test_section19_new_product_context_switch_points_to_latest_identified_product(_clean_recent_analysis):
    pipeline_a = {
        "pipeline": {"input_type": "text"}, "original_input": {"text": "A產品"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": [], "label_information": {"product_name": "A產品", "brand_name": "A牌"},
            "entities": {"products": ["A產品"], "brands": ["A牌"]},
        }}},
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report_a = {"product_identified": True, "product_name": "A產品", "brand_name": "A牌"}
    analysis_id_a = main._create_product_verification_analysis_context(pipeline_a, report_a, "product_query", "u1")
    main._set_recent_analysis("u1", analysis_id_a)

    pipeline_b = {
        "pipeline": {"input_type": "text"}, "original_input": {"text": "B產品"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": [], "label_information": {"product_name": "B產品", "brand_name": "B牌"},
            "entities": {"products": ["B產品"], "brands": ["B牌"]},
        }}},
        # B 的官方查詢失敗（not_found），但身分本身有明確辨識到。
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report_b = {"product_identified": True, "product_name": "B產品", "brand_name": "B牌"}
    analysis_id_b = main._create_product_verification_analysis_context(pipeline_b, report_b, "product_query", "u1")
    main._set_recent_analysis("u1", analysis_id_b)

    active = main._get_recent_analysis_context("u1")
    assert active is not None
    assert active.get("product_name") == "B產品"
    assert active.get("brand_name") == "B牌"


# ---------------------------------------------------------------------------
# TEST 21 — 「大研生醫魚油跟紅麴」必須走 interaction route，不得先建立
# product="魚油、紅麴" 再去 Product Retrieval（見既有 _looks_like_
# interaction_pair_text() 的既有 gate，本輪只補這個具體案例的迴歸測試）。
# ---------------------------------------------------------------------------


def test_test21_brand_prefixed_pair_text_routes_to_interaction_not_composite_product():
    label_info = {"product_name": None, "brand_name": "大研生醫"}
    assert main._looks_like_interaction_pair_text("大研生醫魚油跟紅麴", label_info) is True


def test_test21_resolved_product_name_does_not_trigger_interaction_gate():
    # 已經有明確 product_name 時（真的是一個產品名稱，不是交互作用配對
    # 文字），不應該被交互作用 gate 攔截，避免誤傷真正的複合產品名稱
    # （例如「維生素B群+維生素C錠」）。
    label_info = {"product_name": "維生素B群+維生素C錠", "brand_name": "測試品牌"}
    assert main._looks_like_interaction_pair_text("維生素B群+維生素C錠", label_info) is False


# ---------------------------------------------------------------------------
# Section 21 — 逐項 Regression Freeze，補齊本輪迴歸清單中尚未有自動化測試
# 覆蓋的具體案例（其餘 18 項已由既有／本檔案前述測試涵蓋，見完成報告的
# TEST mapping）。
# ---------------------------------------------------------------------------


def test_freeze_item1_taisugar_fish_oil_reports_health_food_permit():
    from report_agent import generate_product_query_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "台糖精選魚油膠囊"},
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {
            "claims": [], "label_information": {"product_name": "精選魚油膠囊", "brand_name": "台糖"},
            "entities": {"products": ["精選魚油膠囊"], "brands": ["台糖"]},
        }}},
        "product_retrieval_stage": {
            "status": "found", "source": "neo4j",
            "product": {
                "product_name": "台糖精選魚油膠囊", "brand_name": "台糖",
                "record_type": "health_food_permit", "license_no": "衛署健食規字第000003號",
                "ingredients": ["魚油"],
            },
            "attempted_sources": ["neo4j"],
        },
    }
    report = generate_product_query_report(pipeline_result)
    assert report.get("record_type") == "health_food_permit"
    assert report.get("license_no") == "衛署健食規字第000003號"
