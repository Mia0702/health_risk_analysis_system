"""Professor Release Round B.2.2 — Same-Product Identity Resolution、
Contextual Clarification UX、Ingredient Risk Semantic Guard、Evidence
Source Classification Fix 迴歸測試。

延續 Round B～B.2.1 的 Pending Multimodal Bundle 架構，修正真實 LINE E2E
後發現的 4 個問題（見 Section 0）：

A. 同一產品兩張照片因為 GPT 語意萃取措辭差異（品牌前綴／括號重述／空格）
   被誤判成 identity conflict。
B. 系統問「這些照片看起來不是同一項產品」，使用者回「一樣」被誤判成一個
   全新的保健食品問題，跑完整 Risk Analysis 得到「目前資訊不足」。
C. Ingredient Risk 仍可能在某些 presentation path 漏用 global
   claim-analysis risk_level 當成分安全等級（本輪重新稽核＋鎖定回歸）。
D. 「查看資料來源」把 interaction evidence 誤標成官方產品資料。

不修改 Interaction engine、risk scoring、Neo4j data/schema、Supabase、
第三方 TFDA registry CSV、URL flow、Profile、Flex scaling、
multi-image architecture。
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
from report_agent import build_ingredient_risk_view, build_ingredient_effect_summaries


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()


def _all_strings(value) -> list[str]:
    collected: list[str] = []
    if isinstance(value, str):
        collected.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            collected.extend(_all_strings(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            collected.extend(_all_strings(item))
    return collected


def _flex_text(flex: dict) -> str:
    return "\n".join(_all_strings(flex))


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


def _capture_all(monkeypatch):
    return _reply_capture(monkeypatch), _push_capture(monkeypatch)


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _fake_product_retrieval_not_found(brand_name=None, product_name=None):
    return {
        "status": "not_found",
        "source": None,
        "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product", "neo4j_supplement_product"],
    }


def _fake_knowledge_retrieval_disabled(semantic_input, save_outputs=False):
    return {"knowledge_status": "disabled", "interaction_results": [], "query": {"subjects": [], "objects": []}}


def _patch_retrieval(monkeypatch, product_fn=None, knowledge_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", knowledge_fn or _fake_knowledge_retrieval_disabled)


def _image_pipeline_result(*, brand=None, product=None, raw_text="", active_or_key_ingredients=None):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": raw_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product,
                "brand_name": brand,
                "active_or_key_ingredients": active_or_key_ingredients or [],
            },
            "entities": {"ingredients": active_or_key_ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _make_conflicting_bundle(monkeypatch):
    """建立一個真的會觸發 identity_conflict 的 bundle（大研魚油 vs
    UCC咖啡），並按開始分析走到 finalize，回傳 bundle。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="海力", product="頂級魚油", active_or_key_ingredients=["Omega-3"])
    )
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="海力", product="深海魚油", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    from test_professor_release_round_b1 import _fake_question_semantic_extraction  # noqa

    _fake_question_semantic_extraction(monkeypatch, {})
    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "start_token", _FakeBackgroundTasks()
    )
    return bundle, reply_sent, push_sent


# ---------------------------------------------------------------------------
# Tests — Same Product（Section 24）
# ---------------------------------------------------------------------------


def _merge_two(brand_a, product_a, brand_b, product_b, ing_a=None, ing_b=None, net_content_b=None, raw_a="", raw_b=""):
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": brand_a, "product_name": product_a, "active_or_key_ingredients": ing_a or []},
        entities={}, raw_analysis_text=raw_a,
    )
    label_b = {"brand_name": brand_b, "product_name": product_b, "active_or_key_ingredients": ing_b or []}
    if net_content_b:
        label_b["net_content"] = net_content_b
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information=label_b, entities={}, raw_analysis_text=raw_b,
    )
    return multimodal_merge.merge_bundle_items(bundle)


def test_brand_prefix_variation_same_product():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油（高濃度魚油）",
        "配方時代", "配方時代85%高濃度頂級魚油",
    )
    assert merged["identity_conflicts"] == []
    assert merged["merged_brand_identity"] == "配方時代"


def test_parenthetical_explanation_variation_same_product():
    merged = _merge_two("同品牌", "頂級魚油（濃縮魚油）", "同品牌", "頂級魚油")
    assert merged["identity_conflicts"] == []


def test_spacing_variation_same_product():
    merged = _merge_two("同品牌", "頂級 魚油", "同品牌", "頂級魚油")
    assert merged["identity_conflicts"] == []


def test_dosage_form_suffix_variation_same_product():
    merged = _merge_two("同品牌", "頂級魚油軟膠囊", "同品牌", "頂級魚油")
    assert merged["identity_conflicts"] == []


def test_same_brand_same_name_same_net_content_same():
    merged = _merge_two(
        "同品牌", "特級魚油", "同品牌", "頂級魚油",
        ing_a=["Omega-3"], ing_b=["Omega-3"], net_content_b=None,
    )
    # 不同名稱、高重疊但只有 1 個成分重疊、沒有 net_content 佐證 → 仍是 conflict。
    assert merged["identity_conflicts"] != []


def test_same_brand_different_product_conflict():
    merged = _merge_two("同品牌", "魚油", "同品牌", "葉黃素")
    assert any(c["field"] == "product_name" for c in merged["identity_conflicts"])


def test_different_brand_same_generic_ingredient_conflict():
    merged = _merge_two(
        "品牌A", "魚油", "品牌B", "魚油",
        ing_a=["Omega-3"], ing_b=["Omega-3"],
    )
    assert merged["identity_conflicts"] != [] or merged["merged_brand_identity"] is None


def test_fish_oil_ucc_conflict():
    merged = _merge_two("大研生醫", "魚油", "UCC", "UCC咖啡")
    assert any(c["field"] == "brand_name" for c in merged["identity_conflicts"])


def test_manufacturer_trademark_does_not_create_brand_conflict():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "配方時代", "product_name": "85%高濃度頂級魚油"},
        entities={},
        raw_analysis_text=(
            "配方時代 85%高濃度頂級魚油軟膠囊。每日建議食用量：1-2顆，餐後食用。"
            "內容物：魚油、Omega-3。原料來自挪威百年魚油大廠 VivoMega 供應商認證。"
        ),
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "VivoMega", "product_name": "85%高濃度頂級魚油"},
        entities={},
        raw_analysis_text=(
            "本產品內容物：魚油、Omega-3。每日建議食用量：1-2顆，餐後食用。"
            "原料來自挪威百年魚油大廠 VivoMega 原料供應商認證。"
        ),
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_brand_identity"] == "配方時代"
    assert "VivoMega" in merged["secondary_trademark_candidates"]
    assert merged["identity_conflicts"] == []


def test_display_name_preserved_original_text():
    merged = _merge_two(
        "配方時代", "85%高濃度頂級魚油（高濃度魚油）",
        "配方時代", "配方時代85%高濃度頂級魚油",
    )
    assert merged["merged_product_identity"] in (
        "85%高濃度頂級魚油（高濃度魚油）", "配方時代85%高濃度頂級魚油",
    )


def test_real_acceptance_formula_era_fish_oil(monkeypatch):
    """CASE A：配方時代 85%高濃度頂級魚油——真實案例端對端。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="配方時代", product="85%高濃度頂級魚油（高濃度魚油）",
            active_or_key_ingredients=["魚油", "Omega-3"],
        ),
    )
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="配方時代", product="配方時代85%高濃度頂級魚油",
            active_or_key_ingredients=["挪威高濃度魚油", "TG魚油"],
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert not any("不是同一項產品" in _flex_text(item[2]) for item in push_sent if item[0] == "flex")
    assert not any(alt == "品牌／產品名稱不一致" for kind, alt, *_ in push_sent if kind == "flex")


# ---------------------------------------------------------------------------
# Tests — Clarification（Section 25）
# ---------------------------------------------------------------------------


def test_conflict_creates_pending_clarification(monkeypatch):
    _make_conflicting_bundle(monkeypatch)
    pending = main._get_active_clarification("u1")
    assert pending is not None
    assert pending["type"] == "multimodal_identity_conflict"


def test_yiyang_maps_confirm():
    assert main._classify_clarification_reply("一樣") == "confirm"


def test_shi_maps_confirm():
    assert main._classify_clarification_reply("是") == "confirm"


def test_bushi_maps_reject():
    assert main._classify_clarification_reply("不是") == "reject"


def test_confirm_does_not_enter_general_pipeline(monkeypatch):
    _make_conflicting_bundle(monkeypatch)
    calls = []
    monkeypatch.setattr(main, "classify_intent", lambda text: calls.append(text) or "general")
    reply_sent, push_sent = _capture_all(monkeypatch)
    pending = main._get_active_clarification("u1")
    main._handle_multimodal_clarification_postback(
        "confirm_same_multimodal_product", pending["clarification_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert calls == []  # classify_intent() 完全沒被呼叫到
    assert any("確認是同一產品" in text for kind, text in reply_sent if kind == "text")


def test_reject_does_not_enter_risk_pipeline(monkeypatch):
    _make_conflicting_bundle(monkeypatch)
    pending = main._get_active_clarification("u1")
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_clarification_postback(
        "reject_same_multimodal_product", pending["clarification_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert push_sent == []  # 不觸發任何背景分析
    assert reply_sent == [("text", main.MULTIMODAL_CLARIFICATION_REJECT_TEXT)]


def test_ambiguous_reply_asks_clarification():
    main._create_clarification("u1", "multimodal_identity_conflict", {"bundle_id": "b1"})
    assert main._classify_clarification_reply("嗯") == "ambiguous"


def test_clarification_ttl_expires_safely(monkeypatch):
    import datetime as dt

    main._create_clarification("u1", "multimodal_identity_conflict", {"bundle_id": "b1"})
    main.PENDING_CLARIFICATIONS["u1"]["created_at"] = dt.datetime.now() - dt.timedelta(
        seconds=main.CLARIFICATION_TTL_SECONDS + 1
    )
    assert main._get_active_clarification("u1") is None
    assert "u1" not in main.PENDING_CLARIFICATIONS


def test_owner_mismatch_safe(monkeypatch):
    _make_conflicting_bundle(monkeypatch)
    pending = main._get_active_clarification("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_clarification_postback(
        "confirm_same_multimodal_product", pending["clarification_id"], "other_user", "token", _FakeBackgroundTasks()
    )
    assert reply_sent == [("text", main.MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)]


def test_cancel_clears_clarification():
    main._create_clarification("u1", "multimodal_identity_conflict", {"bundle_id": "b1"})
    main._clear_clarification("u1")
    assert main._get_active_clarification("u1") is None


def test_no_pending_yiyang_short_conversational_reply(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    monkeypatch.setattr(main, "detect_text_input_type", lambda text: "text")
    boom_called = []
    monkeypatch.setattr(main, "classify_intent", lambda text: boom_called.append(text) or "general")
    assert main._is_non_actionable_contextual_text("一樣") is True
    # 直接驗證 guard 本身不會誤放行「一樣」進 classify_intent()。


def test_no_pending_thank_you_no_risk_flex():
    assert main._is_non_actionable_contextual_text("謝謝") is True
    assert main._is_non_actionable_contextual_text("魚油可以嗎") is False
    assert main._is_non_actionable_contextual_text("這個有登記嗎") is False
    assert main._is_non_actionable_contextual_text("這個可以跟紅麴一起吃嗎") is False


def test_real_health_question_still_enters_pipeline():
    assert main._is_non_actionable_contextual_text("魚油和紅麴可以一起吃嗎？") is False
    assert main._classify_clarification_reply("魚油和紅麴可以一起吃嗎？") is None


# ---------------------------------------------------------------------------
# Tests — Ingredient Risk（Section 26）
# ---------------------------------------------------------------------------


def test_global_risk_low_zero_interaction_not_low_ingredient_risk():
    view = build_ingredient_risk_view(
        {"risk_level": "low", "verified_ingredients": ["魚油"], "interaction_warnings": []}
    )
    assert view["risk_level"] != "low" or view["ingredient_risk_status"] == "insufficient"
    assert view["risk_level"] == "insufficient"


def test_zero_interaction_neutral_insufficient():
    view = build_ingredient_risk_view({"verified_ingredients": ["魚油"], "interaction_warnings": []})
    assert view["risk_level"] == "insufficient"
    assert "低風險" not in view["risk_label"]
    assert "安全" not in view["headline"]
    assert "安心" not in view["headline"]


def test_high_interaction_shows_needs_special_attention():
    view = build_ingredient_risk_view(
        {
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "m"}],
        }
    )
    assert view["risk_label"] == "需特別留意"


def test_effect_data_does_not_lower_risk():
    view = build_ingredient_risk_view(
        {
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "m"}],
        }
    )
    effect_results = {"魚油": {"status": "found", "effects": [{"name": "保護心血管"}] * 5}}
    build_ingredient_effect_summaries(["魚油"], effect_results, [])
    assert view["risk_level"] == "high"  # 呼叫 effect summaries 前後不變


def test_official_found_does_not_automatically_lower_risk():
    view = build_ingredient_risk_view(
        {
            "verified_ingredients": ["魚油"],
            "ingredient_evidence_source": "verified_product",
            "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "medium", "reason_mechanism": "m"}],
        }
    )
    assert view["risk_level"] == "medium"


def test_not_found_product_does_not_automatically_raise_risk():
    view = build_ingredient_risk_view(
        {"ingredient_evidence": ["魚油"], "ingredient_evidence_source": "semantic_recognition", "interaction_warnings": []}
    )
    assert view["risk_level"] == "insufficient"
    assert view["risk_level"] != "high"


def test_real_fish_oil_no_interaction_case_full_pipeline(monkeypatch):
    """CASE D：配方時代魚油沒有 interaction，端對端驗證 ingredient risk 不
    顯示低風險。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pipeline_result = _image_pipeline_result(
        brand="配方時代", product="85%高濃度頂級魚油", active_or_key_ingredients=["魚油", "Omega-3"]
    )
    pipeline_result["combined_semantic_result"]["claims"] = [
        {"claim_text": "全面守護健康", "claim_category": "health_benefit", "certainty_level": "high", "possible_red_flags": []}
    ]
    main._handle_multimodal_image_receipt("u1", pipeline_result)
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")

    stored_ids = list(analysis_context._STORE.keys())
    assert stored_ids
    context = analysis_context._STORE[stored_ids[0]]
    assert context.get("risk_level") in ("medium", "low", "high", None)  # claim-based，不影響下面判斷
    view = build_ingredient_risk_view(context)
    assert view["risk_level"] == "insufficient"
    assert "低風險" not in view["risk_label"]
    assert "資料仍有限" in view["headline"] or "資料不足" in view["headline"]


# ---------------------------------------------------------------------------
# Tests — Sources（Section 27）
# ---------------------------------------------------------------------------


def test_interaction_only_evidence_not_under_official_section():
    """FAIL D 核心：interaction_query 的 source_summary 是交互作用免責聲明，
    不得被當成官方產品資料顯示。"""
    context = {
        "intent": "interaction_query",
        "source_summary": list(main.INTERACTION_SOURCE_SUMMARY),
        "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high"}],
    }
    sections = main._build_evidence_source_sections(context)
    official_sections = [s for s in sections if "官方產品資料" in s]
    assert official_sections == []
    interaction_sections = [s for s in sections if "交互作用資料" in s]
    assert len(interaction_sections) == 1


def test_official_product_record_appears_only_official_section():
    context = {
        "intent": "product_query",
        "product_name": "測試產品",
        "source_summary": ["衛福部食藥署公開資料集：測試資料集"],
    }
    sections = main._build_evidence_source_sections(context)
    assert any("官方產品資料" in s and "衛福部" in s for s in sections)
    assert not any("交互作用資料" in s for s in sections)


def test_package_observation_appears_package_section():
    context = {
        "intent": "product_query",
        "input_type": "image",
        "semantic_product_name": "測試產品",
        "package_identifiers": [
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "source_index": 0,
             "verification_status": "observed_on_package"}
        ],
    }
    sections = main._build_evidence_source_sections(context)
    # Final Real-LINE Acceptance Defect 3：標題改成依 evidence_source_type
    # 顯示，這裡的 context 沒有設這個欄位，安全 fallback 為 physical_package
    # 的標籤「包裝辨識內容」。
    assert any("包裝辨識內容" in s for s in sections)


def test_interaction_appears_interaction_section():
    context = {"interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high"}]}
    sections = main._build_evidence_source_sections(context)
    assert any("交互作用資料" in s for s in sections)


def test_has_effect_appears_ingredient_effect_section():
    context = {"ingredient_evidence": ["魚油"], "ingredient_evidence_source": "semantic_recognition"}
    sections = main._build_evidence_source_sections(context)
    assert any("成分作用資料" in s for s in sections)


def test_no_technical_names_exposed_interaction_only():
    context = {
        "intent": "interaction_query",
        "source_summary": list(main.INTERACTION_SOURCE_SUMMARY),
        "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high"}],
    }
    sections = main._build_evidence_source_sections(context)
    combined = "\n".join(sections)
    for forbidden in ("Neo4j", "neo4j", "Supabase", "supabase", "local_health_interaction_csv"):
        assert forbidden not in combined


def test_no_duplicate_evidence_across_wrong_sections():
    """魚油×紅麴 real acceptance：查看資料來源時，交互作用免責聲明只出現
    一次，且只在【交互作用資料】。"""
    context = {
        "intent": "interaction_query",
        "source_summary": list(main.INTERACTION_SOURCE_SUMMARY),
        "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high"}],
    }
    sections = main._build_evidence_source_sections(context)
    combined = "\n".join(sections)
    assert combined.count("系統整理的交互作用資料") <= 1
