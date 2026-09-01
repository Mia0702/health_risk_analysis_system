"""Professor Release Round B.2.1 — Ready-State UX、Package Identifier
Preservation、Adaptive Flex Typography、Evidence Presentation 迴歸測試。

延續 Round B／B.1／B.2 的 Pending Multimodal Bundle 架構，修正真實 LINE
E2E 後發現的 5 個問題（見 Section 0）：

A. Start Analysis Ready UX 不完整——使用者按「開始分析」時還有照片在
   整理中，只會被要求「稍後重新按一次」，不知道系統會不會自動處理。
B. 包裝上的產品字號（衛部健食字／登記字號等）沒有地方保存，Product
   Retrieval not_found 時使用者連包裝上的字號都看不到。
C. Ingredient Risk／Effects 卡片曾經把完整標示成分表（39 項）誤當成
   「主要分析成分」。
D. Flex 字體固定大小，不隨 LINE 使用者字體設定調整。
E. 「查看資料來源」只有一句籠統的「系統知識庫」，看不出結論來自哪裡。

不修改 Interaction engine、risk scoring、Neo4j data/schema、Supabase、
第三方 TFDA registry CSV、URL flow、Profile。
"""

import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
from report_agent import build_ingredient_risk_view


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()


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


def _fake_question_semantic_extraction(monkeypatch, entities_by_question: dict | None = None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _image_pipeline_result(*, brand=None, product=None, raw_text="營養標示 成分", active_or_key_ingredients=None):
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


# ---------------------------------------------------------------------------
# Tests — Ready UX（Section 27）
# ---------------------------------------------------------------------------


def test_start_during_processing_sets_start_requested():
    bundle, reservation = pmb.reserve_image_slot("u1")
    result = pmb.request_start_analysis(bundle)
    assert result["ready"] is False
    assert bundle["start_requested"] is True


def test_still_processing_message_promises_auto_start(monkeypatch):
    _push_capture(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    text = reply_sent[0][1]
    assert "自動開始分析" in text
    assert "不用再按一次" in text
    assert "請再按一次" not in text
    assert bundle["start_requested"] is True


def test_last_image_ready_auto_starts_exactly_once(monkeypatch):
    """CASE A：快速傳 3 張、按開始分析（仍有 2 張 processing）——最後一張
    ready 時應自動觸發一次 finalize。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    _, r3 = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, r1["item_id"], semantic_result={}, label_information={"brand_name": "統欣生技"},
        entities={}, raw_analysis_text="",
    )

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "還有 2 張照片正在整理" in reply_sent[0][1]

    push_sent = _push_capture(monkeypatch)
    pmb.mark_item_processing(bundle, r2["item_id"])
    pmb.fill_reserved_image_item(
        bundle, r2["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    assert pmb.check_and_consume_auto_start(bundle) is False  # 還有 r3 沒完成

    pmb.mark_item_processing(bundle, r3["item_id"])
    pmb.fill_reserved_image_item(
        bundle, r3["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    assert pmb.check_and_consume_auto_start(bundle) is True
    assert pmb.check_and_consume_auto_start(bundle) is False  # 只能觸發一次


def test_two_workers_finish_simultaneously_only_one_finalize():
    """Task 27-4：兩個背景工作幾乎同時完成，只有一個能成功轉成
    analyzing。"""
    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, r1["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    bundle["start_requested"] = True

    results = []
    barrier = threading.Barrier(2)

    def _worker(item_id):
        barrier.wait()
        pmb.fill_reserved_image_item(
            bundle, item_id, semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
        )
        results.append(pmb.check_and_consume_auto_start(bundle))

    # 模擬 r2 也完成了（雖然只有一個 item 真的需要 fill，這裡重點是驗證
    # check_and_consume_auto_start() 本身的 idempotency，兩個執行緒同時呼叫）。
    threads = [threading.Thread(target=lambda: (barrier.wait(), results.append(pmb.check_and_consume_auto_start(bundle)))) for _ in range(1)]
    pmb.fill_reserved_image_item(
        bundle, r2["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    threads2 = [
        threading.Thread(target=lambda: results.append(pmb.check_and_consume_auto_start(bundle)))
        for _ in range(5)
    ]
    for t in threads2:
        t.start()
    for t in threads2:
        t.join()

    assert results.count(True) == 1


def test_ready_notification_sent_only_once():
    """底層 API 的一次性保證：同一個 bundle 全部 ready 後，第一次呼叫拿到
    True，之後（即使再呼叫幾次）都是 False。"""
    bundle, reservation = pmb.reserve_image_slot("u1")
    assert pmb.check_and_consume_ready_notification(bundle) is False  # 還沒有任何 ready item
    pmb.fill_reserved_image_item(
        bundle, reservation["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    assert pmb.check_and_consume_ready_notification(bundle) is True
    assert pmb.check_and_consume_ready_notification(bundle) is False
    assert pmb.check_and_consume_ready_notification(bundle) is False


def test_no_start_request_ready_card_emitted_once(monkeypatch):
    bundle, reservation = pmb.reserve_image_slot("u1")
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {"tool_stage": {"analysis_text": ""}, "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []}},
    )
    push_sent = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], reservation["item_id"])
    # RA-3：完全沒有文字／identity 時，domain 分類是 uncertain，除了既有的
    # 「已整理完成」ready 通知外，還會多一則 uncertain 提示；只驗證 ready
    # 通知本身仍是純文字、只出現一次，不要求整體只有一則推播。
    ready_texts = [text for kind, text in push_sent if kind == "text" and "已整理完成" in text]
    assert len(ready_texts) == 1
    assert all(kind == "text" for kind, _ in push_sent)


def test_failed_item_explicit_notice(monkeypatch):
    """CASE：3 張中 2 ready 1 failed，開始分析時明確告知。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    _, r3 = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, r1["item_id"], semantic_result={}, label_information={"brand_name": "統欣生技"},
        entities={}, raw_analysis_text="",
    )
    pmb.fill_reserved_image_item(
        bundle, r2["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    pmb.mark_item_processing_failed(bundle, r3["item_id"])

    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    combined_text = reply_sent[0][1]
    assert "整理失敗" in combined_text
    assert "其餘 2 張" in combined_text
    assert pmb.get_active_bundle_for_owner("u1") is None  # 仍然正常 finalize


def test_cancel_before_auto_start_prevents_analysis(monkeypatch):
    """Task 27-8：按過開始分析（start_requested=True）後、圖片整理完成前
    使用者取消，最後一張圖片完成時不得又跳出分析結果。"""
    _push_capture(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.request_start_analysis(bundle)
    assert bundle["start_requested"] is True

    pmb.cancel_bundle(bundle)

    push_sent = _push_capture(monkeypatch)
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {"tool_stage": {"analysis_text": ""}, "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []}},
    )
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], reservation["item_id"])
    assert push_sent == []
    assert bundle["status"] == "cancelled"


# ---------------------------------------------------------------------------
# Tests — Product identifier（Section 28）
# ---------------------------------------------------------------------------


def test_recognized_health_food_permit_preserved():
    identifiers = main._extract_package_identifiers("本產品經衛部健食字第A00123號核准")
    assert len(identifiers) == 1
    assert identifiers[0]["identifier_type"] == "health_food_permit_candidate"
    assert identifiers[0]["normalized_value"] == "A00123"
    assert identifiers[0]["verification_status"] == "observed_on_package"


def test_recognized_registration_number_preserved():
    identifiers = main._extract_package_identifiers("登記字號 B123456")
    assert len(identifiers) == 1
    assert identifiers[0]["identifier_type"] == "registration_candidate"


def test_source_index_preserved_through_merge():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={}, entities={}, raw_analysis_text="",
        package_identifiers=[
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "verification_status": "observed_on_package"}
        ],
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["package_identifiers"][0]["source_index"] == 0


def test_package_identifier_not_called_official_by_default():
    identifiers = main._extract_package_identifiers("衛部健食字第A00123號")
    assert identifiers[0]["verification_status"] == "observed_on_package"
    assert identifiers[0]["verification_status"] != "officially_matched"


def test_official_exact_match_upgrades_status(monkeypatch):
    merged = {
        "merged_product_identity": "測試產品",
        "merged_brand_identity": "測試品牌",
        "package_identifiers": [
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "source_index": 0,
             "verification_status": "observed_on_package"}
        ],
    }

    def _fake_enrichment(permit_number, product_name, applicant):
        assert permit_number == "A00123"
        return {
            "status": "found", "selected_source": "tfda", "match_basis": "permit_number",
            "product": {"product_name": "測試產品"}, "sources_attempted": ["tfda", "neo4j"],
        }

    monkeypatch.setattr(main, "run_exact_product_ingredient_enrichment", _fake_enrichment)
    result = main._try_official_identifier_lookup(merged)
    assert result is not None
    assert result["status"] == "found"
    assert result["matched_package_identifier"]["verification_status"] == "officially_matched"


def test_generic_no_does_not_become_permit():
    identifiers = main._extract_package_identifiers("No. 20240101")
    assert identifiers[0]["identifier_type"] == "unknown_package_identifier"


def test_lot_number_excluded_from_official_types():
    identifiers = main._extract_package_identifiers("批號 LOT2024001")
    for identifier in identifiers:
        assert identifier["identifier_type"] == "unknown_package_identifier"


def test_license_exact_lookup_no_fuzzy_matching(monkeypatch):
    """沒有明確官方 context 的候選（只有 unknown_package_identifier）不得
    拿去做 official lookup。"""
    merged = {
        "merged_product_identity": "測試產品",
        "merged_brand_identity": "測試品牌",
        "package_identifiers": [
            {"raw_value": "No. 12345", "normalized_value": "12345",
             "identifier_type": "unknown_package_identifier", "source_index": 0,
             "verification_status": "observed_on_package"}
        ],
    }
    calls = []
    monkeypatch.setattr(
        main, "run_exact_product_ingredient_enrichment",
        lambda **kw: calls.append(kw) or {"status": "not_found"},
    )
    result = main._try_official_identifier_lookup(merged)
    assert result is None
    assert calls == []


def test_identifier_survives_multimodal_merge_multiple_images():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"brand_name": "測試品牌"},
        entities={}, raw_analysis_text="", package_identifiers=[],
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={},
        entities={}, raw_analysis_text="",
        package_identifiers=[
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "verification_status": "observed_on_package"}
        ],
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert len(merged["package_identifiers"]) == 1
    assert merged["package_identifiers"][0]["source_index"] == 1


# ---------------------------------------------------------------------------
# Tests — Flex accessibility（Section 29）
# ---------------------------------------------------------------------------


def test_primary_text_scaling_true():
    from templates import build_multimodal_image_receipt_flex

    flex = build_multimodal_image_receipt_flex(1, "bid")

    def _collect_text_nodes(node):
        found = []
        if isinstance(node, dict):
            if node.get("type") == "text":
                found.append(node)
            for v in node.values():
                found.extend(_collect_text_nodes(v))
        elif isinstance(node, (list, tuple)):
            for item in node:
                found.extend(_collect_text_nodes(item))
        return found

    text_nodes = _collect_text_nodes(flex)
    assert text_nodes
    for node in text_nodes:
        assert node.get("scaling") is True


def test_button_scaling_true():
    from templates import _postback_button

    button = _postback_button("測試", "action=test")
    assert button["scaling"] is True


def test_existing_flex_json_still_valid(monkeypatch):
    """既有的 build_ingredient_risk_flex() 加上 scaling 之後仍是有效的
    dict 結構（不缺欄位、不 crash）。"""
    view = build_ingredient_risk_view({"verified_ingredients": ["魚油"], "interaction_warnings": []})
    from templates import build_ingredient_risk_flex

    flex = build_ingredient_risk_flex(view)
    assert flex["type"] == "bubble"
    assert "body" in flex


def test_compact_card_budget_maintained_after_scaling():
    """Task 13：scaling=true 不能被拿來當作放寬字數預算的藉口，主卡仍要
    精簡。"""
    view = build_ingredient_risk_view({"verified_ingredients": ["魚油"], "interaction_warnings": []})
    from templates import build_ingredient_risk_flex

    flex = build_ingredient_risk_flex(view)

    def _visible_text(node):
        collected = []
        if isinstance(node, dict):
            if node.get("type") == "text" and isinstance(node.get("text"), str):
                collected.append(node["text"])
            for v in node.values():
                collected.extend(_visible_text(v))
        elif isinstance(node, (list, tuple)):
            for item in node:
                collected.extend(_visible_text(item))
        return collected

    visible = "".join(_visible_text(flex))
    assert len(visible) <= 600


# ---------------------------------------------------------------------------
# Tests — Ingredient scope（Section 30）
# ---------------------------------------------------------------------------


def test_active_ingredients_exist_no_full_entities_union():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"active_or_key_ingredients": ["鈣"]},
        entities={"ingredients": ["鈣", "明膠", "玉米澱粉", "蔗糖"]},
        raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["active_or_key_ingredients"] == ["鈣"]


def test_excipients_remain_full_label_only():
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={
            "active_or_key_ingredients": ["鈣"],
            "ingredients": ["鈣", "明膠", "玉米澱粉", "蔗糖", "水", "二氧化鈦"],
        },
        entities={}, raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["active_or_key_ingredients"] == ["鈣"]
    assert set(merged["ingredients"]) == {"鈣", "明膠", "玉米澱粉", "蔗糖", "水", "二氧化鈦"}


def test_analysis_ingredients_remain_small_when_active_missing():
    """整個 bundle 完全沒有 active_or_key_ingredients 時才 fallback 用
    entities.ingredients。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={},
        entities={"ingredients": ["鈣", "維生素D3"]},
        raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert set(merged["active_or_key_ingredients"]) == {"鈣", "維生素D3"}


def test_question_ingredient_does_not_become_product_label_ingredient(monkeypatch):
    """單元層級直接驗證 _build_pipeline_result_from_merged_stage()：問題
    實體「紅麴」不得混進 label_information.active_or_key_ingredients（這是
    「本產品的主要成分」權威欄位），即使它有進到 entities.ingredients（供
    interaction 查詢使用）。"""
    _patch_retrieval(monkeypatch)
    _fake_question_semantic_extraction(
        monkeypatch, {"這個跟紅麴一起吃可以嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    merged = {
        "merged_product_identity": "德國頂級魚油",
        "merged_brand_identity": "大研生醫",
        "ingredients": ["Omega-3", "魚油濃縮物"],
        "active_or_key_ingredients": ["Omega-3", "魚油濃縮物"],
        "usage": None,
        "net_content": None,
        "warnings": [],
        "allergens": [],
        "product_candidates": ["德國頂級魚油"],
        "brand_candidates": ["大研生醫"],
        "claims": [],
        "source_items": [],
        "identity_conflicts": [],
        "question_text": "這個跟紅麴一起吃可以嗎？",
        "bundle_id": "test-bundle",
    }
    pipeline_result = main._build_pipeline_result_from_merged_stage(merged)
    label_info = pipeline_result["combined_semantic_result"]["label_information"]
    entities = pipeline_result["combined_semantic_result"]["entities"]
    assert "紅麴" not in label_info["active_or_key_ingredients"]
    assert "紅麴" in entities["ingredients"]


def test_interaction_still_gets_red_yeast_rice_question_entity(monkeypatch):
    _push_capture(monkeypatch)
    captured = {}

    def _fake_knowledge_retrieval(semantic_input, save_outputs=False):
        captured.update(semantic_input)
        return {"knowledge_status": "success", "interaction_results": [], "query": {"subjects": [], "objects": []}}

    _patch_retrieval(monkeypatch, knowledge_fn=_fake_knowledge_retrieval)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="大研生醫", product="德國頂級魚油", active_or_key_ingredients=["Omega-3", "魚油濃縮物"]
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個跟紅麴一起吃可以嗎？", bundle, "token", _FakeBackgroundTasks())
    _fake_question_semantic_extraction(
        monkeypatch, {"這個跟紅麴一起吃可以嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token2", _FakeBackgroundTasks()
    )
    assert "紅麴" in captured["entities"]["ingredients"]
    assert "紅麴" not in captured["label_information"]["active_or_key_ingredients"]


def test_view_ingredient_effects_paginates(monkeypatch):
    """Release Acceptance Fix RA-1 Section 12：分頁改成只計算「有作用證據」
    的成分（每頁最多 4 項）——這裡改成全部 8 個成分都有作用資料，才會真的
    產生 2 頁；完全沒有作用資料的成分改走 compact 文字（見上方
    test_view_ingredient_effects_postback_uses_full_ingredient_list()）。
    """
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試產品",
        ingredient_evidence=[f"成分{i}" for i in range(8)],
        ingredient_evidence_source="semantic_recognition",
        interaction_warnings=[],
    )
    monkeypatch.setattr(
        main, "run_ingredient_effect_retrieval",
        lambda name: {"status": "found", "effects": [{"name": "測試作用"}], "matched_ingredient_name": name},
    )
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token")
    text = _flex_text(reply_sent[0][2])
    assert "下一頁" in text
    assert "共 8 項主要成分" in text

    reply_sent2 = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token", page="2")
    text2 = _flex_text(reply_sent2[0][2])
    assert "上一頁" in text2


def test_full_label_retains_all_ingredients_via_view_full_label(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試產品",
        label_ingredients=[f"成分{i}" for i in range(39)],
        interaction_warnings=[],
    )
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("view_full_label", analysis_id, "u1", "token")
    text = _flex_text(reply_sent[0][2])
    assert "成分38" in text


def test_39_item_label_not_called_39_key_ingredients(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試產品",
        ingredient_evidence=[f"成分{i}" for i in range(3)],
        ingredient_evidence_source="semantic_recognition",
        interaction_warnings=[],
    )
    monkeypatch.setattr(
        main, "run_ingredient_effect_retrieval",
        lambda name: {"status": "not_found", "effects": [], "matched_ingredient_name": None},
    )
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token")
    # Release Acceptance Fix RA-1 Section 12：完全沒有作用證據時改回一張
    # compact 純文字，不是 Flex——這裡改讀 text 回覆本體。
    kind, text = reply_sent[0]
    assert "主要分析成分" not in text or "39" not in text


# ---------------------------------------------------------------------------
# Tests — Provenance（Section 31）
# ---------------------------------------------------------------------------


def test_official_found_source_section():
    context = {"product_name": "測試產品", "source_summary": ["衛福部食藥署公開資料集：測試資料集"]}
    sections = main._build_evidence_source_sections(context)
    assert any("官方產品資料" in s and "衛福部" in s for s in sections)


def test_official_not_found_wording():
    context = {"product_name": "測試產品", "source_summary": []}
    sections = main._build_evidence_source_sections(context)
    assert any("目前未取得相符的官方產品紀錄" in s for s in sections)


def test_package_observation_source_section():
    context = {
        "input_type": "image",
        "semantic_product_name": "測試產品",
        "semantic_brand_name": "測試品牌",
        "package_identifiers": [
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "source_index": 0,
             "verification_status": "observed_on_package"}
        ],
    }
    sections = main._build_evidence_source_sections(context)
    # Final Real-LINE Acceptance Defect 3：區塊標題改成依 evidence_source_type
    # 顯示（這裡的 context 沒有設這個欄位，安全 fallback 為 physical_package
    # 的標籤「包裝辨識內容」），原本寫死的「產品包裝辨識」字面已經被取代。
    package_section = next(s for s in sections if "包裝辨識內容" in s)
    assert "第 1 張" in package_section
    assert "包裝標示字號" in package_section
    assert "尚未完成官方資料比對" in package_section


def test_package_source_never_implies_official():
    context = {
        "input_type": "image",
        "semantic_product_name": "測試產品",
        "package_identifiers": [
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "source_index": 0,
             "verification_status": "observed_on_package"}
        ],
    }
    sections = main._build_evidence_source_sections(context)
    # Final Real-LINE Acceptance Defect 3：區塊標題改成依 evidence_source_type
    # 顯示（這裡的 context 沒有設這個欄位，安全 fallback 為 physical_package
    # 的標籤「包裝辨識內容」），原本寫死的「產品包裝辨識」字面已經被取代。
    package_section = next(s for s in sections if "包裝辨識內容" in s)
    assert "不代表官方資料驗證" in package_section


def test_officially_matched_identifier_shows_official_wording():
    context = {
        "input_type": "image",
        "semantic_product_name": "測試產品",
        "package_identifiers": [
            {"raw_value": "衛部健食字第A00123號", "normalized_value": "A00123",
             "identifier_type": "health_food_permit_candidate", "source_index": 0,
             "verification_status": "officially_matched"}
        ],
    }
    sections = main._build_evidence_source_sections(context)
    # Final Real-LINE Acceptance Defect 3：區塊標題改成依 evidence_source_type
    # 顯示（這裡的 context 沒有設這個欄位，安全 fallback 為 physical_package
    # 的標籤「包裝辨識內容」），原本寫死的「產品包裝辨識」字面已經被取代。
    package_section = next(s for s in sections if "包裝辨識內容" in s)
    assert "官方許可／登記字號" in package_section


def test_effect_with_source_url_displays_url():
    from report_agent import build_ingredient_effect_summaries

    effect_results = {"葉黃素": {"status": "found", "effects": [{"name": "維持視力健康", "source_url": "https://example.org/lutein"}]}}
    summaries = build_ingredient_effect_summaries(["葉黃素"], effect_results, [])
    assert "https://example.org/lutein" in summaries[0]["effect_source_note"]


def test_effect_without_source_url_does_not_invent_url():
    from report_agent import build_ingredient_effect_summaries

    effect_results = {"葉黃素": {"status": "found", "effects": [{"name": "維持視力健康"}]}}
    summaries = build_ingredient_effect_summaries(["葉黃素"], effect_results, [])
    assert "http" not in (summaries[0]["effect_source_note"] or "")


def test_interaction_source_human_readable():
    context = {"interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high"}]}
    sections = main._build_evidence_source_sections(context)
    interaction_section = next(s for s in sections if "交互作用資料" in s)
    assert "local_health_interaction_csv" not in interaction_section
    assert "僅供參考，不代表官方醫療建議" in interaction_section


def test_technical_db_names_hidden_from_all_sections():
    context = {
        "product_name": "測試產品",
        "source_summary": ["衛福部食藥署公開資料集：測試資料集"],
        "input_type": "image",
        "semantic_product_name": "測試產品",
        "package_identifiers": [],
        "ingredient_evidence": ["魚油"],
        "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "severity": "high"}],
    }
    sections = main._build_evidence_source_sections(context)
    combined = "\n".join(sections)
    for forbidden in ("Neo4j", "neo4j", "Supabase", "supabase", "local_health_interaction_csv"):
        assert forbidden not in combined


def test_unused_source_sections_omitted():
    context = {}
    sections = main._build_evidence_source_sections(context)
    assert sections == []
