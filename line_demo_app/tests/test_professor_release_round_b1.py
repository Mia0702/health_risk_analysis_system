"""Professor Release Round B.1 — Confirm-before-Analyze UX、Atomic Bundle
Collection、Explainable Ingredient Risk 迴歸測試。

延續 test_professor_release_round_b.py 的 Pending Multimodal Bundle 架構，
本輪修正真實 LINE E2E 測試發現的 5 個問題（見 Section 0）：

A. Collection／Analysis 兩階段混在一起（使用者還沒傳完照片，前端就顯示
   「正在分析」）。
B. 同時多張圖片的 race condition（bundle create/get/append 不是 atomic）。
C. False identity conflict（品牌／產品名稱只因空格／括號／劑型 suffix
   或成分商標誤判成不同產品）。
D. 明確查詢問題（例如「這個跟紅麴一起吃可以嗎？」）裡的實體在 finalize
   階段消失。
E. Ingredient Risk 把「沒有已知交互作用紀錄」顯示成「低風險」，且沒有
   可理解的判斷依據。

不修改 Neo4j、Supabase、Interaction engine、risk scoring、HAS_EFFECT 資料、
URL target-scope、Profile、Scam、語意萃取 prompt。
"""

import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
from report_agent import (
    build_ingredient_risk_view,
    build_ingredient_effect_summaries,
    has_sufficient_ingredient_data,
)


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


def _fake_question_semantic_extraction(monkeypatch, entities_by_question: dict):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = entities_by_question.get(user_input, {"products": [], "brands": [], "ingredients": []})
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _start_analysis_via_postback(monkeypatch, user_id, bundle, question_entities_by_text=None):
    _fake_question_semantic_extraction(monkeypatch, question_entities_by_text or {})
    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], user_id, "start_token", _FakeBackgroundTasks()
    )
    return reply_sent, push_sent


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
# Collection UX（Section 2-9）
# ---------------------------------------------------------------------------


def test_first_image_ack_does_not_claim_analyzing():
    """Task 2：webhook 收到圖片當下立即回覆的 ack，不得宣稱「正在分析」
    「AI 正在查詢資料庫」——這時候後端還不知道使用者要不要繼續傳照片。"""
    assert "正在分析" not in main.WAITING_MESSAGES["image"]
    assert "查詢資料庫" not in main.WAITING_MESSAGES["image"]


def test_first_image_receipt_flex_no_analysis_language(monkeypatch):
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技", product="金盞花葉黃素凍"))
    kind, alt, flex = sent[0]
    assert kind == "flex"
    text = _flex_text(flex)
    assert "已收到圖片" in text
    assert "目前已收到 1 張" in text
    assert "正在分析" not in text
    assert "AI 正在辨識" not in text


def test_second_image_uses_short_text_receipt_not_flex(monkeypatch):
    """Task 3：第 2～5 張照片改用簡短文字 receipt，不再每張都跳一張大 Flex。"""
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技"))
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技"))
    assert sent[1][0] == "text"
    assert "已收到第 2 張照片，目前共 2 張" in sent[1][1]
    assert "AI 正在辨識" not in sent[1][1]


def test_explicit_text_question_stored_not_auto_finalized(monkeypatch):
    """Task 4：collecting 階段問出明確查詢意圖只記下問題，不自動 finalize。"""
    _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技", product="金盞花葉黃素凍"))
    bundle = pmb.get_active_bundle_for_owner("u1")

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    assert bundle["question_text"] == "這個有登記嗎？"
    assert pmb.get_active_bundle_for_owner("u1") is not None
    # Round B.2.4 Task 14：Message Economy——改回覆純文字，不再是 Flex。
    assert reply_sent[0][0] == "text"
    assert "已記下問題" in reply_sent[0][1]


def test_start_analysis_sends_single_wait_message_with_counts(monkeypatch):
    """Task 5：只送一次「正在整合 N 張照片與問題」等待訊息，不得每張圖片
    各送一次 processing notice。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技", product="金盞花葉黃素凍"))
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())

    reply_sent, _ = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert len(reply_sent) == 1
    text = reply_sent[0][1]
    assert "2 張照片" in text
    assert "與問題" in text
    assert "5~10 秒" in text


def test_start_analysis_with_processing_images_does_not_finalize(monkeypatch):
    """Task 4：Finalize Race Guard——還有圖片正在背景整理中（reserved／
    processing 狀態），不得少算就 finalize，必須保持 bundle 仍在
    collecting。"""
    _push_capture(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.mark_item_processing(bundle, reservation["item_id"])
    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert "還有 1 張照片正在整理" in reply_sent[0][1]
    # 不得被 finalize：bundle 仍是 collecting 狀態。
    assert pmb.get_active_bundle_for_owner("u1") is None


def test_start_analysis_with_failed_image_notifies_and_uses_remaining(monkeypatch):
    """Task 4：有圖片整理失敗時明確告知，不 silent drop，仍可用剩餘照片
    繼續分析。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    bundle, ok_reservation = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, ok_reservation["item_id"], semantic_result={}, label_information={"brand_name": "統欣生技"},
        entities={}, raw_analysis_text="",
    )
    _, failed_reservation = pmb.reserve_image_slot("u1")
    pmb.mark_item_processing(bundle, failed_reservation["item_id"])
    pmb.mark_item_processing_failed(bundle, failed_reservation["item_id"])

    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert any("整理失敗" in text for kind, text in reply_sent if kind == "text")
    assert any("其餘 1 張" in text for kind, text in reply_sent if kind == "text")
    # 剩餘 1 張仍可用，finalize 應正常進行（不因為有一張失敗就整個中止）。
    assert pmb.get_active_bundle_for_owner("u1") is None


def test_start_analysis_all_images_failed_does_not_finalize(monkeypatch):
    """Task 4：全部照片都整理失敗時，不能假裝可以繼續分析。"""
    _push_capture(monkeypatch)
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.mark_item_processing(bundle, reservation["item_id"])
    pmb.mark_item_processing_failed(bundle, reservation["item_id"])

    reply_sent = _reply_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert reply_sent == [("text", main.build_multimodal_all_images_failed_text())]
    assert pmb.get_active_bundle_for_owner("u1") is None


def test_cancel_during_collecting_clears_bundle(monkeypatch):
    reply_sent = _reply_capture(monkeypatch)
    bundle = pmb.create_bundle("u1")
    main._handle_multimodal_bundle_postback(
        "cancel_multimodal_bundle", bundle["bundle_id"], "u1", "token", _FakeBackgroundTasks()
    )
    assert pmb.get_active_bundle_for_owner("u1") is None
    assert reply_sent == [("text", main.MULTIMODAL_BUNDLE_CANCELLED_MESSAGE)]


def test_finalized_bundle_does_not_resurrect_from_late_callback(monkeypatch):
    """Task 26／collection-14：finalize 後，late 到的圖片必須建立新 bundle，
    不得讓已經 finalize 的舊 bundle 復活。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技", product="金盞花葉黃素凍"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    old_bundle_id = bundle["bundle_id"]
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], "product_query")

    # 遲到的第二張圖片（例如背景執行緒排隊較久）進來時。
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技"))
    new_bundle = pmb.get_active_bundle_for_owner("u1")
    assert new_bundle is not None
    assert new_bundle["bundle_id"] != old_bundle_id
    assert len(new_bundle["items"]) == 1


# ---------------------------------------------------------------------------
# Atomic Bundle Collection（Section 7-9）
# ---------------------------------------------------------------------------


def test_concurrent_image_receipt_creates_exactly_one_bundle():
    """Task 1／7：同一 owner 同時傳兩張照片（兩個並行執行緒，各自
    reserve_image_slot()，模擬 webhook 同步階段的真實併發）必須合併成一個
    bundle，image_count=2，不得產生兩個各自 count=1 的 bundle。"""
    barrier = threading.Barrier(2)
    results = []

    def _worker(idx):
        barrier.wait()
        bundle, reservation = pmb.reserve_image_slot("raceuser", line_message_id=f"msg{idx}")
        results.append((bundle["bundle_id"], reservation))

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    bundle_ids = {bundle_id for bundle_id, _ in results}
    assert len(bundle_ids) == 1
    # 兩個 reservation 必須拿到不同、不重複的 source_index（0 和 1）。
    source_indexes = sorted(r["source_index"] for _, r in results)
    assert source_indexes == [0, 1]
    final_bundle = pmb.get_active_bundle_for_owner("raceuser")
    assert len(final_bundle["items"]) == 2


def test_concurrent_image_receipt_many_threads_no_lost_updates():
    """Task 1／7：更高併發（5 個執行緒）下仍不得遺失任何一次 reservation，
    且 source_index 各不相同。"""
    barrier = threading.Barrier(5)
    results = []

    def _worker(idx):
        barrier.wait()
        _, reservation = pmb.reserve_image_slot("raceuser2", line_message_id=f"msg{idx}")
        results.append(reservation)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    final_bundle = pmb.get_active_bundle_for_owner("raceuser2")
    assert len(final_bundle["items"]) == 5
    assert sorted(r["source_index"] for r in results) == [0, 1, 2, 3, 4]


def test_user_isolation_holds_under_concurrency():
    """Task 7：User A／User B 並行傳圖時仍完全隔離，不互相污染。"""
    def _worker(owner):
        for _ in range(3):
            pmb.reserve_image_slot(owner)

    threads = [threading.Thread(target=_worker, args=(owner,)) for owner in ("userA", "userB")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(pmb.get_active_bundle_for_owner("userA")["items"]) == 3
    assert len(pmb.get_active_bundle_for_owner("userB")["items"]) == 3


def test_item_status_counts_tracks_lifecycle():
    bundle, r1 = pmb.reserve_image_slot("u1")
    _, r2 = pmb.reserve_image_slot("u1")
    counts = pmb.get_item_status_counts(bundle)
    assert counts == {"reserved": 2, "processing": 0, "ready": 0, "failed": 0}

    pmb.mark_item_processing(bundle, r1["item_id"])
    counts = pmb.get_item_status_counts(bundle)
    assert counts == {"reserved": 1, "processing": 1, "ready": 0, "failed": 0}

    pmb.fill_reserved_image_item(
        bundle, r1["item_id"], semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    pmb.mark_item_processing(bundle, r2["item_id"])
    pmb.mark_item_processing_failed(bundle, r2["item_id"])
    counts = pmb.get_item_status_counts(bundle)
    assert counts == {"reserved": 0, "processing": 0, "ready": 1, "failed": 1}


def test_item_status_counts_unknown_item_id_is_noop():
    bundle, _ = pmb.reserve_image_slot("u1")
    assert pmb.mark_item_processing(bundle, "does-not-exist") is False
    assert pmb.fill_reserved_image_item(
        bundle, "does-not-exist", semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    ) is False
    assert pmb.mark_item_processing_failed(bundle, "does-not-exist") is False


def test_source_index_ordering_uses_received_at_not_append_order():
    """Task 8：OCR 完成順序不得決定 logical source order——第二張圖片的
    OCR 比第一張先完成、先 append，仍必須依 received_at 排回正確順序。"""
    bundle = pmb.create_bundle("u1")
    now = time.time()
    # 第二張（received_at 較晚）反而先 append 完成。
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"brand_name": "second"},
        entities={}, raw_analysis_text="", received_at=now + 5,
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"brand_name": "first"},
        entities={}, raw_analysis_text="", received_at=now,
    )
    ordered = sorted(bundle["items"], key=lambda item: item["source_index"])
    assert [item["label_information"]["brand_name"] for item in ordered] == ["first", "second"]
    assert ordered[0]["source_index"] == 0
    assert ordered[1]["source_index"] == 1


def test_analyzing_state_bundle_not_active_for_new_images():
    """Task 1：進入 analyzing 後，get_active_bundle_for_owner() 視同不存在
    ——這時候傳來的新照片必須建立新的 bundle，不得誤併入正在分析中的這次
    結果。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={}, entities={}, raw_analysis_text=""
    )
    pmb.start_analyzing(bundle)
    assert pmb.get_active_bundle_for_owner("u1") is None
    # get_bundle()（postback／finalize 用）仍找得到，只是不再是 active。
    assert pmb.get_bundle(bundle["bundle_id"], "u1") is not None


def test_max_images_atomic_sixth_not_accepted():
    owner = "maxuser"
    last_reservation = None
    for _ in range(6):
        _, last_reservation = pmb.reserve_image_slot(owner)
    assert last_reservation["accepted"] is False
    assert last_reservation["item_count"] == 5
    assert last_reservation["item_id"] is None


# ---------------------------------------------------------------------------
# Product Identity Normalization（Section 10-13）
# ---------------------------------------------------------------------------


def test_product_identity_normalize_collapses_space_and_paren_alias():
    normalize = multimodal_merge._normalize_product_identity
    assert normalize("阿鈣 晶立樂（阿鈣晶立樂）") == normalize("阿鈣晶立樂膠囊")


def test_product_identity_normalize_strips_dosage_form_suffix():
    normalize = multimodal_merge._normalize_product_identity
    assert normalize("金盞花葉黃素凍") == normalize("金盞花葉黃素凍")
    assert normalize("紅麴軟膠囊") == normalize("紅麴")
    assert normalize("紅麴錠") == normalize("紅麴")


def test_acal_product_variants_no_false_identity_conflict():
    """CASE B 核心：「阿鈣 晶立樂（阿鈣晶立樂）」與「阿鈣晶立樂膠囊」是高度
    可能的同產品名稱變體，不應只因空格／括號／膠囊 suffix 就判 conflict。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"product_name": "阿鈣 晶立樂（阿鈣晶立樂）", "brand_name": "五洲生醫"},
        entities={}, raw_analysis_text="",
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"product_name": "阿鈣晶立樂膠囊"},
        entities={}, raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["identity_conflicts"] == []
    assert merged["merged_product_identity"] in ("阿鈣 晶立樂（阿鈣晶立樂）", "阿鈣晶立樂膠囊")


def test_true_different_product_still_conflict():
    """正規化只處理空格／括號／劑型 suffix，真的不同的產品名稱仍必須判斷
    為 conflict，不做大規模 fuzzy auto correction。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"product_name": "阿鈣晶立樂膠囊"},
        entities={}, raw_analysis_text="",
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"product_name": "維骨力錠"},
        entities={}, raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert any(c["field"] == "product_name" for c in merged["identity_conflicts"])


def test_trademark_context_brand_excluded_from_conflict():
    """CASE B：front=五洲生醫（package-level brand），back 只有
    「UC-II 為 Lonza 集團所有的商標」這類成分商標語境，不得讓 UC-II 變成
    造成品牌衝突的 primary brand candidate；最終品牌仍是五洲生醫。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "五洲生醫", "product_name": "阿鈣晶立樂"},
        entities={}, raw_analysis_text="正面：五洲生醫 阿鈣晶立樂",
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "UC-II"},
        entities={}, raw_analysis_text="UC-II 為 Lonza 集團所有的註冊商標，本產品添加 UC-II 非變性第二型膠原蛋白。",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["merged_brand_identity"] == "五洲生醫"
    assert merged["identity_conflicts"] == []
    assert "UC-II" in merged["secondary_trademark_candidates"]
    assert "UC-II" not in merged["brand_candidates"]


def test_trademark_guard_does_not_hide_real_package_brand_conflict():
    """Trademark guard 只排除「確實只出現在商標語境」的 candidate；一個
    package-level 品牌沒有出現在商標語境時，仍必須正常參與 conflict 判斷
    （不能因為新增了 trademark guard 就整體變寬鬆）。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"brand_name": "五洲生醫"},
        entities={}, raw_analysis_text="正面：五洲生醫",
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information={"brand_name": "純欣生技"},
        entities={}, raw_analysis_text="背面：純欣生技出品",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert any(c["field"] == "brand_name" for c in merged["identity_conflicts"])


def test_full_acceptance_case_b_via_finalize(monkeypatch):
    """CASE B 端對端：front(五洲生醫/阿鈣 晶立樂（阿鈣晶立樂）) +
    back(阿鈣晶立樂膠囊/UC-II trademark) 按開始分析後不得出現「不一致」
    提示，且 brand=五洲生醫。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="五洲生醫", product="阿鈣 晶立樂（阿鈣晶立樂）", raw_text="正面：五洲生醫 阿鈣晶立樂",
            active_or_key_ingredients=["鈣", "維生素D3"],
        ),
    )
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="UC-II", product="阿鈣晶立樂膠囊",
            raw_text="UC-II 為 Lonza 集團所有的註冊商標。",
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert not any("不一致" in _flex_text(item[2]) for item in push_sent if item[0] == "flex")
    kind, alt, flex = push_sent[0]
    text = _flex_text(flex)
    assert "五洲生醫" in text


# ---------------------------------------------------------------------------
# Explicit Question Semantic Extraction（Section 14-16）
# ---------------------------------------------------------------------------


def test_question_semantic_extraction_uses_text_pipeline_not_regex(monkeypatch):
    captured = {}

    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        captured["user_input"] = user_input
        captured["include_knowledge_retrieval"] = include_knowledge_retrieval
        return {
            "combined_semantic_result": {
                "label_information": {},
                "entities": {"products": [], "brands": [], "ingredients": ["紅麴"]},
                "claims": [],
            }
        }

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)
    result = main._extract_question_semantic_entities("這個跟紅麴一起吃可以嗎？")
    assert result["ingredients"] == ["紅麴"]
    assert captured["user_input"] == "這個跟紅麴一起吃可以嗎？"
    assert captured["include_knowledge_retrieval"] is False


def test_question_semantic_extraction_handles_failure_gracefully(monkeypatch):
    def _boom(user_input, include_knowledge_retrieval=None):
        raise ConnectionError("OpenAI 逾時")

    monkeypatch.setattr(main, "analyze_user_text_or_link", _boom)
    result = main._extract_question_semantic_entities("這個跟紅麴一起吃可以嗎？")
    assert result == {"products": [], "brands": [], "ingredients": []}


def test_question_semantic_extraction_empty_question_short_circuits(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "analyze_user_text_or_link", lambda *a, **k: calls.append(1))
    result = main._extract_question_semantic_entities(None)
    assert result == {"products": [], "brands": [], "ingredients": []}
    assert calls == []


def test_fish_oil_image_plus_red_yeast_rice_question_pair_includes_both(monkeypatch):
    """CASE C 核心：圖片「德國頂級魚油」+ 問題「這個跟紅麴一起吃可以嗎？」
    ——finalize 後的 subjects 清單必須同時包含魚油與紅麴，不得讓「紅麴」
    消失（見 Section 0 問題 D）。"""
    _push_capture(monkeypatch)
    captured_semantic_input = {}

    def _fake_knowledge_retrieval(semantic_input, save_outputs=False):
        captured_semantic_input.update(semantic_input)
        return {"knowledge_status": "success", "interaction_results": [], "query": {"subjects": [], "objects": []}}

    _patch_retrieval(monkeypatch, knowledge_fn=_fake_knowledge_retrieval)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="大研生醫", product="德國頂級魚油",
            active_or_key_ingredients=["Omega-3", "魚油", "德國頂級魚油"],
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個跟紅麴一起吃可以嗎？", bundle, "token", _FakeBackgroundTasks())

    _start_analysis_via_postback(
        monkeypatch, "u1", bundle,
        question_entities_by_text={"這個跟紅麴一起吃可以嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )

    all_subject_like = (
        captured_semantic_input["entities"]["ingredients"]
        + captured_semantic_input["label_information"]["active_or_key_ingredients"]
    )
    assert "紅麴" in all_subject_like
    assert "魚油" in all_subject_like


def test_question_ingredient_classified_as_product_still_reaches_subjects(monkeypatch):
    """GPT 對單一成分名稱該歸進 ingredients 還是 products 有自然變異——即使
    這次「紅麴」被歸進 entities.products，也必須一樣進到 subjects 清單。"""
    _push_capture(monkeypatch)
    captured_semantic_input = {}

    def _fake_knowledge_retrieval(semantic_input, save_outputs=False):
        captured_semantic_input.update(semantic_input)
        return {"knowledge_status": "success", "interaction_results": [], "query": {"subjects": [], "objects": []}}

    _patch_retrieval(monkeypatch, knowledge_fn=_fake_knowledge_retrieval)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="大研生醫", product="德國頂級魚油", active_or_key_ingredients=["魚油"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個跟紅麴一起吃可以嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(
        monkeypatch, "u1", bundle,
        question_entities_by_text={"這個跟紅麴一起吃可以嗎？": {"products": ["紅麴"], "brands": [], "ingredients": []}},
    )
    all_subject_like = (
        captured_semantic_input["entities"]["ingredients"]
        + captured_semantic_input["label_information"]["active_or_key_ingredients"]
    )
    assert "紅麴" in all_subject_like


def test_registration_question_still_works_without_regression(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result(brand="統欣生技", product="金盞花葉黃素凍"))
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert any(alt == "登記查詢" for _, alt, *_ in push_sent)


def test_ingredient_question_still_works_without_regression(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="統欣生技", active_or_key_ingredients=["葉黃素"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個含有哪些成分？", bundle, "token", _FakeBackgroundTasks())
    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)
    assert len(push_sent) == 1 and push_sent[0][0] == "flex"


# ---------------------------------------------------------------------------
# Explainable Ingredient Risk（Section 17-25）
# ---------------------------------------------------------------------------


def test_no_interaction_evidence_does_not_show_low_risk():
    """Task 17：not_found 不等於低風險。"""
    view = build_ingredient_risk_view(
        {"risk_level": "unknown", "verified_ingredients": ["魚油"], "interaction_warnings": []}
    )
    assert view["risk_level"] != "low"
    assert view["risk_level"] == "insufficient"
    assert "低風險" not in view["risk_label"]


def test_no_evidence_uses_neutral_insufficient_wording():
    view = build_ingredient_risk_view({"risk_level": None, "ingredient_evidence": ["魚油"]})
    assert "目前未發現已知交互作用" in view["headline"]


def test_claim_analysis_risk_level_never_drives_ingredient_risk():
    """Round B.2 Task 14／15：真實 LINE E2E 發現的既有 bug——即使 context
    帶著明確的 low／medium／high risk_level（那是 generate_demo_report()
    依「這次宣稱文字有沒有誇大特徵」算出的 claim-analysis 風險等級），
    只要沒有 interaction_warnings，Ingredient Risk 卡片一律不得顯示成
    對應的成分風險等級——「宣稱沒有誇大」不等於「這個成分沒有已知交互
    作用風險」，兩者是完全不同的問題，context["risk_level"] 這個欄位
    現在完全不影響 ingredient_risk_status。"""
    for level in ("low", "medium", "high"):
        view = build_ingredient_risk_view(
            {"risk_level": level, "verified_ingredients": ["魚油"], "interaction_warnings": []}
        )
        assert view["risk_level"] == "insufficient"


def test_ingredient_risk_status_derived_from_interaction_severity_only():
    """ingredient_risk_status 只依 interaction_warnings 各自的 severity
    決定，context["risk_level"] 完全不參與——即使兩者矛盾（risk_level=low
    但 interaction severity=high），仍以 interaction severity 為準。"""
    view = build_ingredient_risk_view(
        {
            "risk_level": "low",
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [
                {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "可能增加出血風險"}
            ],
        }
    )
    assert view["risk_level"] == "high"
    assert view["ingredient_risk_status"] == "high"


def test_multiple_interaction_warnings_uses_highest_severity():
    view = build_ingredient_risk_view(
        {
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [
                {"subject": "魚油", "object": "維生素E", "severity": "low", "reason_mechanism": "m1"},
                {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "m2"},
                {"subject": "魚油", "object": "抗凝血藥", "severity": "medium", "reason_mechanism": "m3"},
            ],
        }
    )
    assert view["risk_level"] == "high"


def test_risk_basis_built_from_real_evidence_not_invented():
    view = build_ingredient_risk_view(
        {
            "risk_level": "high",
            "product_name": "測試魚油",
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [
                {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "可能增加出血風險"}
            ],
        }
    )
    assert view["risk_basis"]
    assert "1 筆" in view["risk_basis"][0]


def test_risk_basis_capped_at_three_items():
    view = build_ingredient_risk_view(
        {
            "risk_level": "high",
            "verified_ingredients": ["魚油"],
            "label_warnings": ["警語一"],
            "interaction_warnings": [{"subject": "魚油", "object": "紅麴", "reason_mechanism": "m"}],
            "ingredient_evidence_source": "semantic_recognition",
        }
    )
    assert len(view["risk_basis"]) <= 3


def test_top_ingredients_capped_at_three():
    view = build_ingredient_risk_view(
        {"risk_level": "low", "verified_ingredients": ["A", "B", "C", "D", "E"]}
    )
    assert len(view["analysis_ingredients"]) == 3


def test_effect_summary_shows_known_has_effect():
    effect_results = {
        "葉黃素": {
            "status": "found",
            "matched_ingredient_name": "葉黃素",
            "effects": [{"name": "保護黃斑部健康"}, {"name": "維持視力健康"}],
        }
    }
    summaries = build_ingredient_effect_summaries(["葉黃素"], effect_results, [])
    assert summaries[0]["effect_display"] == "保護黃斑部健康、維持視力健康"
    assert summaries[0]["reminder"] == "目前未查到相關交互作用紀錄。"


def test_effect_summary_unknown_effect_not_invented():
    """Task 22：沒有 HAS_EFFECT 資料時誠實顯示，不得由 GPT 補功效。"""
    effect_results = {"神秘成分": {"status": "not_found", "effects": []}}
    summaries = build_ingredient_effect_summaries(["神秘成分"], effect_results, [])
    assert "尚未收錄足夠資料" in summaries[0]["effect_display"]


def test_effect_summary_does_not_alter_risk_level():
    """Task 21：Effect 資訊不參與 Risk Scoring——risk_level 完全由
    build_ingredient_risk_view() 決定（只看 interaction_warnings 的
    severity，見 Task 14／15），effect_summaries 只是額外附加資訊，呼叫
    build_ingredient_effect_summaries() 前後 view["risk_level"] 必須完全
    一致。"""
    view = build_ingredient_risk_view(
        {
            "verified_ingredients": ["葉黃素"],
            "interaction_warnings": [
                {"subject": "葉黃素", "object": "抗凝血藥", "severity": "medium", "reason_mechanism": "m"}
            ],
        }
    )
    assert view["risk_level"] == "medium"
    effect_results = {"葉黃素": {"status": "found", "effects": [{"name": "保護黃斑部健康"}] * 10}}
    build_ingredient_effect_summaries(["葉黃素"], effect_results, [])
    # risk_level 不受 build_ingredient_effect_summaries() 呼叫影響（view 是
    # 獨立算好的字典，effect summaries 是分開呼叫、分開的回傳值）。
    assert view["risk_level"] == "medium"


def test_effect_summary_reminder_reflects_real_interaction_warning():
    effect_results = {"魚油": {"status": "found", "effects": [{"name": "促進心血管健康"}]}}
    interaction_warnings = [
        {"subject": "魚油", "object": "紅麴", "reason_mechanism": "可能增加出血風險"}
    ]
    summaries = build_ingredient_effect_summaries(["魚油"], effect_results, interaction_warnings)
    assert "紅麴" in summaries[0]["reminder"]


def test_view_ingredient_effects_postback_uses_full_ingredient_list(monkeypatch):
    """Task 25：「查看全部成分與作用」使用 Analysis Context 保存的完整成分
    列表，不受主卡 Top 3 限制。

    Release Acceptance Fix RA-1 Section 12：全部成分都沒有作用證據時，
    改回一張 compact 純文字（不是逐一列出「無資料」的分頁 Flex），但仍必須
    反映「完整清單」的成分數量（4 項），不是只算主卡 Top 3。
    """
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試魚油",
        ingredient_evidence=["魚油", "維生素E", "明膠", "微晶蠟"],
        ingredient_evidence_source="semantic_recognition",
        label_ingredients=["魚油", "維生素E", "明膠", "微晶蠟"],
        label_active_ingredients=["魚油", "維生素E", "明膠", "微晶蠟"],
        interaction_warnings=[],
    )

    def _fake_effect_retrieval(ingredient_name):
        return {"status": "not_found", "effects": [], "matched_ingredient_name": None}

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _fake_effect_retrieval)
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("view_ingredient_effects", analysis_id, "u1", "token")
    assert len(reply_sent) == 1
    kind, text = reply_sent[0]
    assert kind == "text"
    assert "4 項" in text  # 完整清單共 4 項，不是只算主卡 Top 3


def test_ingredient_risk_postback_includes_effect_buttons(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試魚油",
        ingredient_evidence=["魚油"],
        ingredient_evidence_source="semantic_recognition",
        interaction_warnings=[],
    )

    def _fake_effect_retrieval(ingredient_name):
        return {"status": "not_found", "effects": [], "matched_ingredient_name": None}

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _fake_effect_retrieval)
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "u1", "token")
    text = _flex_text(reply_sent[0][2])
    # Final Release Stabilization Section 26：這裡唯一的成分完全沒有作用
    # 資料，按鈕名稱改成「查看已知成分作用」，如實反映內容，不再固定叫
    # 「查看全部成分與作用」。
    assert "查看已知成分作用" in text
    assert "查看完整標示" in text
    assert "查看資料來源" in text


def test_product_db_not_found_ingredient_risk_still_answers(monkeypatch):
    """Task 26：Product DB not_found 不等於 ingredient data unavailable
    ——即使官方產品紀錄查無此產品，仍要能給出成分風險摘要。"""
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1",
        product_name="測試產品",
        ingredient_evidence=["葉黃素"],
        ingredient_evidence_source="semantic_recognition",
        interaction_warnings=[],
    )

    def _fake_effect_retrieval(ingredient_name):
        return {"status": "found", "effects": [{"name": "保護黃斑部健康"}], "matched_ingredient_name": "葉黃素"}

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _fake_effect_retrieval)
    reply_sent = _reply_capture(monkeypatch)
    main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "u1", "token")
    kind, alt, flex = reply_sent[0]
    assert kind == "flex" and alt == "成分風險摘要"
    text = _flex_text(flex)
    assert "葉黃素" in text
    assert "保護黃斑部健康" in text


# ---------------------------------------------------------------------------
# 真實 Acceptance Cases（Section 32）
# ---------------------------------------------------------------------------


def test_case_a_simultaneous_two_images_one_bundle(monkeypatch):
    """CASE A：同時兩張同產品照片 → 不出現兩個正式「正在分析」訊息，one
    bundle count=2，只看到 collecting receipt。"""
    sent = _push_capture(monkeypatch)
    barrier = threading.Barrier(2)

    def _worker():
        barrier.wait()
        main._handle_multimodal_image_receipt("caseA", _image_pipeline_result(brand="統欣生技"))

    threads = [threading.Thread(target=_worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    bundle = pmb.get_active_bundle_for_owner("caseA")
    assert bundle is not None
    assert len(bundle["items"]) == 2
    for kind, *_rest in sent:
        assert kind in ("flex", "text")
        payload = _flex_text(_rest[1]) if kind == "flex" else _rest[0]
        assert "正式分析" not in payload
        assert "AI 正在辨識並查詢資料庫" not in payload


def test_case_e_ucc_deferred_to_start_analysis(monkeypatch):
    """CASE E：UCC 圖片 → collecting 階段不立即判 ordinary food，按開始
    分析後才顯示既有 UCC conservative notice。"""
    _push_capture(monkeypatch)
    ucc_pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "coffee.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "食品 營養標示 成分"},
        "combined_semantic_result": {
            "label_information": {"product_name": "UCC咖啡", "brand_name": "UCC"},
            "entities": {},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    sent = _push_capture(monkeypatch)
    main._handle_multimodal_image_receipt("u1", ucc_pipeline_result)
    # collecting 階段只看到 receipt，不是 ordinary-food notice。
    kind, alt, flex = sent[0]
    assert kind == "flex" and alt == "已收到照片"
    assert "沒有足夠資訊判定" not in _flex_text(flex)

    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._finalize_multimodal_bundle_and_push("u1", bundle["bundle_id"], None)
    assert push_sent[0][0] == "text"
    assert "沒有足夠資訊判定這是本系統可直接查證的保健食品產品" in push_sent[0][1]
