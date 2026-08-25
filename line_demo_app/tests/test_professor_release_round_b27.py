"""Professor Release Round B.2.6 — Usage Evidence Priority & Dosage Safety
Closure。

檔名沿用 test_professor_release_round_b27.py（不是 ticket 建議的 b25），
因為 test_professor_release_round_b25.py／test_professor_release_round_b26.py
已經是前兩輪的既有測試檔案，這裡順延到下一個未使用的編號，不覆蓋既有
測試（符合 ticket Section 9 的「若檔名已存在再順延，不覆蓋」指示）。

P1 bug：B.2.5 的魚油 acceptance answer 曾經是：

「一天2顆，建議隨餐或飯後搭配開水食用，一般保養每日2顆，
加強保養早晚各2顆，食用方法：每日飯後搭配開水食用，多食無益。」

這是不合格的——「一般保養每日2顆」與「加強保養早晚各2顆」是包裝上依
使用情境（一般保養／加強保養）區分的兩種不同攝取量描述，不能被系統
無差別合併成單一食用建議，等於系統在暗示使用者可以自行選擇加量。

本輪把每一句 usage clause 分類成四種 evidence_kind（正式標示欄位／
明確包裝劑量／補充用法說明／行銷或加量式次要敘述），Primary Answer 只
採用前三種，第四種完整保留在 usage_evidence 供 backend／除錯使用，但
不會出現在系統對使用者的建議裡；若被排除的次要敘述帶有跟 Primary 不同
結構的明確劑量，額外附上一句誠實提醒（不是「不一致就整段消失」，也不是
「靜默選一個」）。

不修改 Neo4j、Supabase、Product Retrieval、interaction_checker.py、
interaction_context_classifier.py、HAS_EFFECT、URL flow、Scam、Profile、
Pending Bundle lifecycle、Flex scaling、Golden Dataset、TFDA CSV。規則
全部使用通用關鍵字（食用方法／食用量／建議用量／用法／加強／強效／
密集／加量／加倍／早晚各／一般保養），不 hardcode 任何特定品牌或產品
名稱——測試 fixture 使用魚油／綜合營養錠等範例資料，但程式邏輯本身
完全 generic。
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
import researcher_agent
from multimodal_merge import (
    USAGE_EVIDENCE_KIND_FORMAL_LABEL,
    USAGE_EVIDENCE_KIND_EXPLICIT_DOSAGE,
    USAGE_EVIDENCE_KIND_USAGE_NOTE,
    USAGE_EVIDENCE_KIND_PROMOTIONAL,
    _usage_dosage_signature,
)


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


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _fake_product_retrieval_not_found(brand_name=None, product_name=None):
    return {
        "status": "not_found", "source": None, "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product", "neo4j_supplement_product"],
    }


def _fake_knowledge_retrieval_disabled(semantic_input, save_outputs=False):
    return {"knowledge_status": "disabled", "interaction_results": [], "query": {"subjects": [], "objects": []}}


def _patch_retrieval(monkeypatch, product_fn=None, knowledge_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", knowledge_fn or _fake_knowledge_retrieval_disabled)


def _use_real_knowledge_retrieval(monkeypatch):
    monkeypatch.setattr(main, "run_knowledge_retrieval", researcher_agent.run_knowledge_retrieval)


def _fake_question_semantic_extraction(monkeypatch, entities_by_question=None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _image_pipeline_result(*, brand=None, product=None, usage=None, active_or_key_ingredients=None):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": ""},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product, "brand_name": brand, "usage": usage,
                "active_or_key_ingredients": active_or_key_ingredients or [],
            },
            "entities": {"ingredients": active_or_key_ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _product_pipeline_result(
    *, product_name="配方時代85%高濃度頂級魚油", brand_name="配方時代",
    usage=None, active_ingredients=("Omega-3", "挪威高濃度魚油", "rTG魚油", "魚油"),
):
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": product_name},
        "tool_stage": {"tool_name": "text", "tool_result": {}, "analysis_text": product_name},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product_name, "brand_name": brand_name, "usage": usage,
                "active_or_key_ingredients": list(active_ingredients),
            },
            "entities": {
                "ingredients": list(active_ingredients),
                "products": [product_name] if product_name else [],
                "brands": [brand_name] if brand_name else [],
            },
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _create_recent_analysis(monkeypatch, user_id="u1", **kwargs):
    _patch_retrieval(monkeypatch)
    push_sent = _push_capture(monkeypatch)
    pipeline_result = _product_pipeline_result(**kwargs)
    main._push_pipeline_report_with_intent(user_id, pipeline_result, "product_query")
    assert user_id in main.RECENT_ANALYSIS_BY_OWNER
    return push_sent


def _merge_usages(*usages):
    bundle = pmb.create_bundle("u1")
    for usage in usages:
        pmb.append_image_item(
            bundle, input_type="image", semantic_result={},
            label_information={"brand_name": "測試品牌", "product_name": "測試產品", "usage": usage},
            entities={}, raw_analysis_text="",
        )
    return multimodal_merge.merge_bundle_items(bundle)


FISH_OIL_USAGES = (
    "一天2顆",
    "建議隨餐或飯後搭配開水食用",
    "一般保養每日2顆，加強保養早晚各2顆",
    "食用方法：每日飯後搭配開水食用，多食無益",
)

MULTIVITAMIN_USAGE = "食用方法：一日2錠，於早餐或晚餐後搭配開水食用"


# ---------------------------------------------------------------------------
# Tests 1-9：evidence priority / classification / conflict rules
# ---------------------------------------------------------------------------


def test_1_formal_label_outranks_secondary_note():
    merged = _merge_usages("建議隨餐或飯後搭配開水食用", "食用方法：每日飯後搭配開水食用")
    kinds = {c["raw_text"]: c["evidence_kind"] for c in merged["usage_evidence"]}
    assert kinds["食用方法：每日飯後搭配開水食用"] == USAGE_EVIDENCE_KIND_FORMAL_LABEL
    assert kinds["建議隨餐或飯後搭配開水食用"] == USAGE_EVIDENCE_KIND_USAGE_NOTE
    assert "食用方法：每日飯後搭配開水食用" in merged["usage"]


def test_2_one_day_two_pills_plus_after_meal_complementary():
    merged = _merge_usages("一天2顆", "每日飯後搭配開水食用")
    assert merged["usage_conflict"] is False
    assert "一天2顆" in merged["usage"]
    assert "每日飯後搭配開水食用" in merged["usage"]


def test_3_daily_two_pills_equals_one_day_two_pills():
    assert _usage_dosage_signature("每日2顆") == _usage_dosage_signature("一天2顆")


def test_4_daily_two_pills_not_equal_twice_daily_each():
    assert _usage_dosage_signature("每日2顆") != _usage_dosage_signature("早晚各2顆")


def test_5_primary_answer_excludes_escalation_wording():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert "加強保養早晚各2顆" not in merged["usage"]


def test_6_secondary_evidence_retained_in_backend():
    merged = _merge_usages(*FISH_OIL_USAGES)
    kinds = [c["evidence_kind"] for c in merged["usage_evidence"]]
    assert USAGE_EVIDENCE_KIND_PROMOTIONAL in kinds
    escalation_texts = [
        c["raw_text"] for c in merged["usage_evidence"] if c["evidence_kind"] == USAGE_EVIDENCE_KIND_PROMOTIONAL
    ]
    assert any("加強保養" in text for text in escalation_texts)


def test_7_no_silent_delete_source_evidence():
    merged = _merge_usages(*FISH_OIL_USAGES)
    # 每張照片的原始 usage 整段文字仍完整保留在 source_items 與
    # usage_raw_evidence，不因為 Primary Answer 排除行銷敘述就整段消失。
    raw_texts_in_source_items = [
        item["label_information"].get("usage") for item in merged["source_items"]
    ]
    assert "一般保養每日2顆，加強保養早晚各2顆" in raw_texts_in_source_items
    raw_evidence_texts = [item["text"] for item in merged["usage_raw_evidence"]]
    assert "一般保養每日2顆，加強保養早晚各2顆" in raw_evidence_texts


def test_8_one_day_two_pills_not_rewritten_to_per_time():
    merged = _merge_usages("一天2顆")
    assert merged["usage"] == "一天2顆"
    assert "每次2顆" not in merged["usage"]


def test_9_excess_not_beneficial_preserved():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert "多食無益" in merged["usage"]


# ---------------------------------------------------------------------------
# Tests 10-17：fish-oil / multivitamin acceptance content
# ---------------------------------------------------------------------------


def test_10_fish_oil_primary_answer_compact():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert len(merged["usage"]) < 150


def test_11_fish_oil_primary_contains_two_pills():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert "2顆" in merged["usage"]


def test_12_fish_oil_primary_contains_after_meal_or_with_meal():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert "飯後" in merged["usage"] or "隨餐" in merged["usage"]


def test_13_fish_oil_primary_contains_water():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert "開水" in merged["usage"]


def test_14_fish_oil_primary_contains_excess_not_beneficial():
    merged = _merge_usages(*FISH_OIL_USAGES)
    assert "多食無益" in merged["usage"]


def test_15_multivitamin_one_day_two_tablets():
    merged = _merge_usages(MULTIVITAMIN_USAGE)
    assert "一日2錠" in merged["usage"]


def test_16_multivitamin_breakfast_or_dinner():
    merged = _merge_usages(MULTIVITAMIN_USAGE)
    assert "早餐或晚餐後" in merged["usage"]


def test_17_multivitamin_with_water():
    merged = _merge_usages(MULTIVITAMIN_USAGE)
    assert "搭配開水" in merged["usage"]


# ---------------------------------------------------------------------------
# Tests 18-24：regression（insufficient / follow-up helper reuse / full
# label / interaction / effect source / routing / Flex scaling）
# ---------------------------------------------------------------------------


def test_18_no_usage_data_existing_compact_insufficient(monkeypatch):
    _create_recent_analysis(monkeypatch, usage=None)
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "這個怎麼吃", "token", _FakeBackgroundTasks(), context)
    assert "沒有辨識到清楚的食用方式" in reply_sent[0][1]


def test_19_usage_followup_uses_same_helper(monkeypatch):
    merged = _merge_usages(*FISH_OIL_USAGES)
    _create_recent_analysis(monkeypatch, usage=merged["usage"])
    reply_sent = _reply_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "這個怎麼吃", "token", _FakeBackgroundTasks(), context)
    # follow-up 直接讀 context["label_usage"]，跟 Primary Answer 是同一份
    # 已經依 evidence priority 篩選過的文字，不是另外一套邏輯。
    assert reply_sent[0][1].count(merged["usage"]) == 1
    assert "加強保養早晚各2顆" not in reply_sent[0][1]


def test_20_full_label_retains_original_package_evidence(monkeypatch):
    merged = _merge_usages(*FISH_OIL_USAGES)
    from report_agent import build_full_label_view

    context = {"product_name": "測試產品", "label_usage": merged["usage"]}
    view = build_full_label_view(context)
    assert view["usage"] == merged["usage"]


def test_21_interaction_regression_fish_oil_red_yeast(monkeypatch):
    _create_recent_analysis(monkeypatch, active_ingredients=["魚油"])
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"這個可以跟紅麴一起吃嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    _reply_capture(monkeypatch)
    _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question(
        "u1", "這個可以跟紅麴一起吃嗎？", "token", _FakeBackgroundTasks(), context
    )
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    assert len(interaction_contexts[-1].get("interaction_warnings") or []) == 1


def test_22_effect_source_dedupe_remains_one_url():
    from report_agent import _build_effect_source_note

    effects = [
        {"name": "保護眼睛", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "抗氧化", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
    ]
    note = _build_effect_source_note(effects)
    assert note.count("https://epaper.ntuh.gov.tw/health/201234.html") == 1


def test_23_answer_first_routing_remains_usage_query(monkeypatch):
    from intent_classifier import classify_intent
    assert classify_intent("這個怎麼吃") == "usage_query"
    assert main._is_multimodal_question_intent("usage_query") is True


def test_24_flex_scaling_regression(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage="一天2顆", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    _, _, flex = push_sent[0]

    def _all_text_nodes_scaled(node) -> bool:
        if isinstance(node, dict):
            if node.get("type") == "text" and node.get("scaling") is not True:
                return False
            return all(_all_text_nodes_scaled(v) for v in node.values())
        if isinstance(node, (list, tuple)):
            return all(_all_text_nodes_scaled(v) for v in node)
        return True

    assert _all_text_nodes_scaled(flex) is True


# ---------------------------------------------------------------------------
# Function-level acceptance（Section 11）
# ---------------------------------------------------------------------------


def test_case_a_fish_oil_full_acceptance(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    for usage in FISH_OIL_USAGES:
        main._handle_multimodal_image_receipt(
            "u1", _image_pipeline_result(brand="配方時代", product="85%高濃度頂級魚油", usage=usage, active_or_key_ingredients=["Omega-3"])
        )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個怎麼吃", bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "usage_query")
    _, alt, flex = push_sent[0]
    text = _flex_text(flex)
    assert alt == "食用方式"
    for required in ("2顆", "多食無益", "開水"):
        assert required in text
    assert "飯後" in text or "隨餐" in text
    assert "加強保養早晚各2顆" not in text
    merged = pmb.get_bundle(bundle["bundle_id"], "u1")
    assert bundle["status"] == "finalized"


def test_case_b_multivitamin_direct_answer():
    merged = _merge_usages(MULTIVITAMIN_USAGE)
    assert "一日2錠" in merged["usage"]
    assert "早餐或晚餐後" in merged["usage"]
    assert "開水" in merged["usage"]


def test_case_c_fish_oil_red_yeast_still_one(monkeypatch):
    _create_recent_analysis(monkeypatch, active_ingredients=["魚油"])
    _use_real_knowledge_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"那這個跟紅麴呢？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    _reply_capture(monkeypatch)
    _push_capture(monkeypatch)
    context = main._get_recent_analysis_context("u1")
    main._handle_follow_up_question("u1", "那這個跟紅麴呢？", "token", _FakeBackgroundTasks(), context)
    stored_ids = list(analysis_context._STORE.keys())
    interaction_contexts = [
        analysis_context._STORE[aid] for aid in stored_ids
        if analysis_context._STORE[aid].get("intent") == "interaction_query"
    ]
    assert len(interaction_contexts[-1].get("interaction_warnings") or []) == 1


def test_case_d_lutein_source_url_once():
    from report_agent import _build_effect_source_note

    effects = [
        {"name": "保護眼睛", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "抗氧化", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
        {"name": "降低黃斑部病變風險", "source_url": "https://epaper.ntuh.gov.tw/health/201234.html"},
    ]
    note = _build_effect_source_note(effects)
    assert note.count("https://epaper.ntuh.gov.tw/health/201234.html") == 1
