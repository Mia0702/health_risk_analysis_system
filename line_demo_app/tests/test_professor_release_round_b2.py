"""Professor Release Round B.2 — Atomic Image Reservation、Bundle
Referential Resolution、Interaction Pair Correctness、Ingredient Evidence
Matching 迴歸測試。

延續 Round B／B.1 的 Pending Multimodal Bundle 架構，修正真實 LINE E2E
後發現的 6 個 correctness 問題（見 Section 0）：

A. 同時多張圖片的收據卡片數字／順序混亂（source_index／item_count 曾經
   間接受背景 OCR 完成順序影響）。
B. 圖片產品 × 明確問題沒有建立真正的 interaction pair。
C. 「這個有登記嗎」曾經讓 registration fallback 用指示代名詞本身查詢
   Product DB，覆蓋掉圖片已經正確辨識出的產品身分。
D. 成分作用查詢直接查包裝辨識原文（例如「葉黃素5%」），造成 false
   not_found。
E. Ingredient Risk 曾經直接沿用 claim-analysis 的 risk_level 當成成分風險。
F. Identity conflict 時「查看成分風險」曾經把兩個不同產品的成分 union
   成單一分析。

不修改 Neo4j data/schema、Supabase、TFDA、HAS_EFFECT relationships、
interaction severity/scoring、Profile、URL target-scope、Scam、語意萃取
prompt。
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
import researcher_agent as ra
from report_agent import build_ingredient_risk_view, build_ingredient_effect_summaries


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


# ---------------------------------------------------------------------------
# Semantic-only Collection Pipeline（Section 5／27）
# ---------------------------------------------------------------------------


def test_semantic_only_image_analysis_skips_product_and_knowledge_retrieval(monkeypatch):
    product_calls = []
    knowledge_calls = []
    monkeypatch.setattr(ra, "_run_image_tool", lambda image_path: {"ocr_result": {"text": "正面標示文字"}})
    monkeypatch.setattr(ra, "_extract_text_from_image_tool_result", lambda result: result["ocr_result"]["text"])
    monkeypatch.setattr(
        ra,
        "_run_semantic_extraction",
        lambda text, source_tool, source_type: {
            "extracted_information": {
                "label_information": {"brand_name": "測試品牌", "product_name": "測試產品"},
                "entities": {},
                "claims": [],
            }
        },
    )
    monkeypatch.setattr(ra, "run_product_retrieval", lambda **kw: product_calls.append(kw))
    monkeypatch.setattr(ra, "run_knowledge_retrieval", lambda **kw: knowledge_calls.append(kw))

    result = ra.analyze_user_image_semantic_only("dummy.jpg")

    assert result["status"] == "success"
    assert result["product_retrieval_stage"]["status"] == "skipped"
    assert result["knowledge_retrieval_stage"]["enabled"] is False
    assert result["tool_stage"]["analysis_text"] == "正面標示文字"
    assert product_calls == []
    assert knowledge_calls == []


def test_semantic_only_image_analysis_failure_returns_failed_payload(monkeypatch):
    def _boom(image_path):
        raise RuntimeError("OCR 失敗")

    monkeypatch.setattr(ra, "_run_image_tool", _boom)
    result = ra.analyze_user_image_semantic_only("dummy.jpg")
    assert result["status"] == "failed"
    assert result["error"]["type"] == "RuntimeError"


def test_run_image_analysis_and_push_fills_reserved_item_silently(monkeypatch):
    """RA-3 Section 3 intentional behavior change：舊版預期「填值本身不
    主動推播」，因為「已收到」Flex 原本在 webhook 同步階段（reserve_image_
    slot() 當下）就送出了。RA-3 execution-order 修復後，webhook 同步階段
    只回覆中性 ack（不宣稱是產品照片），真正的「已收到第 N 張照片」
    collection Flex 改到這裡（domain 確認為 SUPPLEMENT_OR_FOOD 之後）才
    推播；如果同時這也是最後一張、bundle 因此變成 ready 且使用者還沒按過
    開始分析，還會再補一次「已整理完成」文字通知（Round B.2.1 Task 4 既有
    行為，未變）。因此這裡現在會看到兩則推播：collection Flex + 已整理
    完成文字，不再是舊版的「只有一則文字」。"""
    bundle, reservation = pmb.reserve_image_slot("u1")
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main,
        "analyze_user_image_semantic_only",
        lambda path: {
            "pipeline": {"input_type": "image"},
            "tool_stage": {"analysis_text": "營養標示 成分 OCR文字"},
            "combined_semantic_result": {
                "label_information": {"brand_name": "測試品牌", "active_or_key_ingredients": ["某成分"]},
                "entities": {},
                "claims": [],
            },
        },
    )
    push_sent = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], reservation["item_id"])

    # RA-3：第一則是 domain 確認後的 collection Flex（見
    # _push_domain_confirmed_receipt()），第二則才是既有的「已整理完成」
    # 文字通知（Round B.2.4 Task 13：仍是純文字，不是 Flex）。
    assert push_sent[0][0] == "flex"
    assert push_sent[1] == ("text", push_sent[1][1])
    assert "已整理完成" in push_sent[1][1]
    counts = pmb.get_item_status_counts(bundle)
    assert counts == {"reserved": 0, "processing": 0, "ready": 1, "failed": 0}
    assert bundle["items"][0]["label_information"]["brand_name"] == "測試品牌"


def test_run_image_analysis_and_push_marks_failed_on_exception_silently(monkeypatch):
    bundle, reservation = pmb.reserve_image_slot("u1")
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)

    def _boom(path):
        raise RuntimeError("OCR crash")

    monkeypatch.setattr(main, "analyze_user_image_semantic_only", _boom)
    push_sent = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", bundle["bundle_id"], reservation["item_id"])

    assert push_sent == []  # Task 4：失敗只在 start_analysis 時才明確告知
    counts = pmb.get_item_status_counts(bundle)
    assert counts == {"reserved": 0, "processing": 0, "ready": 0, "failed": 1}


def test_run_image_analysis_and_push_safe_when_bundle_gone(monkeypatch):
    def _should_not_be_called(*args, **kwargs):
        raise AssertionError("bundle 已不存在時不應該還嘗試下載")

    monkeypatch.setattr(main, "download_line_message_content", _should_not_be_called)
    push_sent = _push_capture(monkeypatch)
    main._run_image_analysis_and_push("u1", "msg1", "does-not-exist-bundle", "does-not-exist-item")
    assert push_sent == []


def test_build_multimodal_image_ack_always_neutral_text_regardless_of_item_count():
    """RA-3 Section 3.1 intentional behavior change：舊版第 1 張照片會直接
    回覆完整的 collection Flex（含開始分析／取消重來按鈕），這正是 RA-3
    稽核出的 execution-order 問題根因——domain 尚未確認前就宣稱「已收到
    產品照片」。修正後 _build_multimodal_image_ack() 一律回覆中性文字，
    不論第幾張照片；真正的 collection Flex／receipt text 改由
    _push_domain_confirmed_receipt() 在背景 domain 分類完成後才推播（見
    test_run_image_analysis_and_push_fills_reserved_item_silently）。
    """
    fake_bundle = {"bundle_id": "bid"}
    kind, payload = main._build_multimodal_image_ack(1, fake_bundle)
    assert kind == "text"
    assert payload == main.MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT
    kind2, payload2 = main._build_multimodal_image_ack(2, fake_bundle)
    assert kind2 == "text"
    assert payload2 == main.MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT


# ---------------------------------------------------------------------------
# Atomic Image Reservation（Section 1-4／21）
# ---------------------------------------------------------------------------


def test_reservation_source_index_not_affected_by_fill_completion_order():
    """Task 1：source_index 在保留當下就已確定，即使第一張的 fill 比第二張
    晚完成，最終順序仍不變。"""
    bundle, r1 = pmb.reserve_image_slot("u1", line_message_id="m1")
    _, r2 = pmb.reserve_image_slot("u1", line_message_id="m2")
    assert r1["source_index"] == 0
    assert r2["source_index"] == 1

    # 第二張先完成填值。
    pmb.fill_reserved_image_item(
        bundle, r2["item_id"], semantic_result={}, label_information={"brand_name": "second"},
        entities={}, raw_analysis_text="",
    )
    pmb.fill_reserved_image_item(
        bundle, r1["item_id"], semantic_result={}, label_information={"brand_name": "first"},
        entities={}, raw_analysis_text="",
    )
    ordered = sorted(bundle["items"], key=lambda item: item["source_index"])
    assert [item["label_information"]["brand_name"] for item in ordered] == ["first", "second"]


def test_three_simultaneous_reservations_one_bundle_count_three():
    barrier = threading.Barrier(3)
    results = []

    def _worker(idx):
        barrier.wait()
        bundle, reservation = pmb.reserve_image_slot("threeuser", line_message_id=f"m{idx}")
        results.append((bundle["bundle_id"], reservation))

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len({bundle_id for bundle_id, _ in results}) == 1
    assert sorted(r["source_index"] for _, r in results) == [0, 1, 2]
    assert len(pmb.get_active_bundle_for_owner("threeuser")["items"]) == 3


def test_late_completion_after_finalize_cannot_resurrect_bundle(monkeypatch):
    """Task 21-7：finalize 後才完成的背景 OCR，不得讓已 finalize 的 bundle
    復活或被誤更新到新 bundle。"""
    bundle, reservation = pmb.reserve_image_slot("u1")
    pmb.fill_reserved_image_item(
        bundle, reservation["item_id"], semantic_result={}, label_information={"brand_name": "統欣生技"},
        entities={}, raw_analysis_text="",
    )
    pmb.finalize_bundle(bundle)

    # 使用者馬上傳了新的一張照片（新 bundle）。
    new_bundle = pmb.create_bundle("u1")
    assert new_bundle["bundle_id"] != bundle["bundle_id"]

    # 這時候「舊」bundle 的背景工作才姍姍來遲地完成——用舊的 bundle_id／
    # item_id 呼叫 _run_image_analysis_and_push()，不得影響新 bundle。
    monkeypatch.setattr(main, "download_line_message_content", lambda message_id, path: path)
    monkeypatch.setattr(
        main, "analyze_user_image_semantic_only",
        lambda path: {"tool_stage": {"analysis_text": ""}, "combined_semantic_result": {"label_information": {}, "entities": {}, "claims": []}},
    )
    push_sent = _push_capture(monkeypatch)
    # 舊 bundle 已 finalize，get_bundle() 仍找得到（opaque id 查詢不受
    # status 影響），fill 只更新舊 bundle 自己的 item，不影響 new_bundle。
    main._run_image_analysis_and_push("u1", "late-msg", bundle["bundle_id"], reservation["item_id"])
    assert push_sent == []
    assert len(new_bundle["items"]) == 0


# ---------------------------------------------------------------------------
# Referential Resolution（Section 6-9／22）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("question", ["這個有登記嗎", "這個", "這款產品合法嗎", "它安全嗎", "該產品有登記嗎"])
def test_deictic_reference_stripped_to_empty(question):
    assert main._strip_deictic_reference(question) == ""


def test_deictic_reference_preserves_explicit_product_name():
    assert main._strip_deictic_reference("維骨力有登記嗎") == "維骨力有登記嗎"


def test_registration_fallback_never_queries_deictic_product_name(monkeypatch):
    """CASE：bundle 已有明確 identity 時，即使觸發完整品名 fallback
    重試，也絕不能用「這個」之類的指示代名詞查詢 Product DB。"""
    captured_queries = []

    def _fake_product_retrieval(brand_name=None, product_name=None):
        captured_queries.append({"brand_name": brand_name, "product_name": product_name})
        return {
            "status": "not_found", "source": None, "product": None,
            "query": {"brand_name": brand_name, "product_name": product_name}, "attempted_sources": [],
        }

    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch, product_fn=_fake_product_retrieval)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="測試品牌", product="測試產品", active_or_key_ingredients=["成分A"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(monkeypatch, "u1", bundle)

    assert captured_queries  # 真的有觸發查詢
    for query in captured_queries:
        assert query["product_name"] != "這個"
        assert (query["product_name"] or "") .find("這個") == -1


def test_no_identity_pure_deictic_question_skips_fallback_retry(monkeypatch):
    """完全沒有 image identity、問題又是純指示代名詞時，fallback_query
    正確變成空字串，不觸發第二次查詢（不是查到「這個」，而是根本不查）。"""
    calls = []

    def _fake_product_retrieval(brand_name=None, product_name=None):
        calls.append({"brand_name": brand_name, "product_name": product_name})
        return {
            "status": "skipped", "source": None, "product": None,
            "query": {"brand_name": brand_name, "product_name": product_name}, "attempted_sources": [],
        }

    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch, product_fn=_fake_product_retrieval)
    main._handle_multimodal_image_receipt("u1", _image_pipeline_result())
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(monkeypatch, "u1", bundle)

    assert len(calls) == 1  # 只有最初那一次 status=skipped 查詢，沒有第二次 fallback retry
    assert calls[0]["product_name"] is None


def test_bundle_brand_survives_empty_question_brand(monkeypatch):
    """Task 9：問題的 label_information.brand_name 是空值時，不得清掉
    bundle 已經從圖片辨識到的品牌。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="五州生醫", product="魚油", active_or_key_ingredients=["Omega-3"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    merged = multimodal_merge.merge_bundle_items(bundle)
    pipeline_result = main._build_pipeline_result_from_merged_stage(merged)
    assert pipeline_result["combined_semantic_result"]["label_information"]["brand_name"] == "五州生醫"


def test_bundle_product_survives_empty_question_product(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="五州生醫", product="阿鈣晶立樂", active_or_key_ingredients=["鈣"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    merged = multimodal_merge.merge_bundle_items(bundle)
    pipeline_result = main._build_pipeline_result_from_merged_stage(merged)
    assert pipeline_result["combined_semantic_result"]["label_information"]["product_name"] == "阿鈣晶立樂"


# ---------------------------------------------------------------------------
# Interaction Pair Correctness（Section 10-13／23）
# ---------------------------------------------------------------------------


def test_bundle_question_interaction_scope_builds_anchor_pair():
    merged = {
        "active_or_key_ingredients": ["Omega-3", "魚油濃縮物", "Fish Oil Concentrate"],
        "merged_product_identity": "德國頂級魚油",
    }
    question_entities = {"ingredients": ["紅麴"], "products": [], "brands": []}
    scope = main._build_bundle_question_interaction_scope(merged, question_entities)
    assert scope["requested_pair_items"] == ["Omega-3", "紅麴"]
    assert scope["explicit_question_items"] == ["紅麴"]


def test_bundle_question_interaction_scope_empty_without_question_items():
    merged = {"active_or_key_ingredients": ["Omega-3"], "merged_product_identity": None}
    scope = main._build_bundle_question_interaction_scope(
        merged, {"ingredients": [], "products": [], "brands": []}
    )
    assert scope["requested_pair_items"] == []


def test_bundle_question_interaction_scope_falls_back_to_product_identity():
    """沒有任何成分資料，只有 merged_product_identity 時，anchor 退回產品名稱。"""
    merged = {"active_or_key_ingredients": [], "merged_product_identity": "德國頂級魚油"}
    scope = main._build_bundle_question_interaction_scope(
        merged, {"ingredients": ["紅麴"], "products": [], "brands": []}
    )
    assert scope["requested_pair_items"] == ["德國頂級魚油", "紅麴"]


def test_case_13_fish_oil_and_red_yeast_rice_real_interaction_pipeline(monkeypatch):
    """CASE C／Section 13 acceptance：不 mock run_knowledge_retrieval，讓
    真正的本地 CSV 交互作用比對執行（不需要外部資料庫連線），驗證
    image+question 的 bundle 路徑得到與已通過的 text-only「魚油和紅麴可以
    一起吃嗎？」一致的結果——interaction_query，且不再顯示「目前資料庫
    未找到可直接確認的交互作用紀錄」。"""
    _push_capture(monkeypatch)
    monkeypatch.setattr(main, "run_product_retrieval", _fake_product_retrieval_not_found)
    _fake_question_semantic_extraction(
        monkeypatch, {"這個可以跟紅麴一起吃嗎？": {"products": [], "brands": [], "ingredients": ["紅麴"]}}
    )
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand="大研生醫", product="德國頂級魚油",
            active_or_key_ingredients=["Omega-3", "魚油濃縮物", "Fish Oil Concentrate"],
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個可以跟紅麴一起吃嗎？", bundle, "token", _FakeBackgroundTasks())

    reply_sent, push_sent = _capture_all(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "token2", _FakeBackgroundTasks()
    )
    assert any(kind == "flex" and alt == "交互作用查詢" for kind, alt, *_ in push_sent)
    kind, alt, flex = next(item for item in push_sent if item[0] == "flex")
    text = _flex_text(flex)
    assert "目前資料庫未找到可直接確認的交互作用紀錄" not in text


# ---------------------------------------------------------------------------
# Ingredient Evidence Matching — Effect Normalization（Section 16／25）
# ---------------------------------------------------------------------------


def test_normalize_ingredient_query_name_strips_percentage():
    assert main._normalize_ingredient_query_name("葉黃素5%") == "葉黃素"
    assert main._normalize_ingredient_query_name("維生素D3 0.25%") == "維生素D3"
    assert main._normalize_ingredient_query_name("維生素B12 0.1%") == "維生素B12"


def test_normalize_ingredient_query_name_no_suffix_unchanged():
    assert main._normalize_ingredient_query_name("紅麴") == "紅麴"
    assert main._normalize_ingredient_query_name("UC-II") == "UC-II"


def test_normalize_ingredient_query_name_does_not_invent_alias():
    """Task 16：不做語意層面的別名替換——正規化不得把 UC-II 換成別的字串
    （只處理機械式的濃度／劑量標示）。"""
    assert main._normalize_ingredient_query_name("UC-II") == "UC-II"
    assert main._normalize_ingredient_query_name("Omega-3") == "Omega-3"


def test_fetch_top_ingredient_effects_queries_normalized_keeps_original_key(monkeypatch):
    captured = []

    def _fake_effect_retrieval(ingredient_name):
        captured.append(ingredient_name)
        return {"status": "found", "effects": [{"name": "保護黃斑部健康"}], "matched_ingredient_name": "葉黃素"}

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _fake_effect_retrieval)
    results = main._fetch_top_ingredient_effects(["葉黃素5%"])
    assert captured == ["葉黃素"]
    assert "葉黃素5%" in results
    assert results["葉黃素5%"]["status"] == "found"


# ---------------------------------------------------------------------------
# Identity Conflict Ingredient Contamination（Section 19-20／26）
# ---------------------------------------------------------------------------


def test_identity_conflict_flex_has_no_ingredient_risk_button(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="大研生醫", product="魚油", active_or_key_ingredients=["Omega-3"])
    )
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="UCC", product="UCC咖啡", active_or_key_ingredients=["咖啡因"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _, push_sent = _start_analysis_via_postback(monkeypatch, "u1", bundle)

    # Round B.2.3：大研生醫魚油 vs UCC咖啡是品牌與產品核心「同時」明確
    # 不同的真實 hard conflict 案例（ticket Section 5／24 測項 6），現在
    # 會走新的 hard conflict 卡片（見
    # multimodal_merge._classify_identity_conflict_level()），不再是舊版
    # 那張帶「是，同一產品」按鈕的卡片——但「不提供查看成分風險按鈕」這個
    # 核心不變量仍然成立，且比舊版更嚴格（連「是，同一產品」都不提供）。
    kind, alt, flex = push_sent[0]
    assert kind == "flex" and alt == "照片看起來是不同產品"
    text = _flex_text(flex)
    assert "查看成分風險" not in text
    assert "是，同一產品" not in text
    assert "不會直接合併分析" in text


def test_identity_conflict_does_not_create_analysis_context(monkeypatch):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="大研生醫", product="魚油", active_or_key_ingredients=["Omega-3"])
    )
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand="UCC", product="UCC咖啡", active_or_key_ingredients=["咖啡因"])
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", "這個有登記嗎？", bundle, "token", _FakeBackgroundTasks())
    _start_analysis_via_postback(monkeypatch, "u1", bundle)

    assert list(analysis_context._STORE.keys()) == []


def test_identity_conflict_per_image_evidence_retained_for_debug():
    """Task 20：per-image 成分證據仍保留在 source_items，供除錯／未來延伸
    使用，只是不包裝成單一產品的成分風險卡。"""
    bundle = pmb.create_bundle("u1")
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "大研生醫", "product_name": "魚油", "active_or_key_ingredients": ["Omega-3"]},
        entities={}, raw_analysis_text="",
    )
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={},
        label_information={"brand_name": "UCC", "product_name": "UCC咖啡", "active_or_key_ingredients": ["咖啡因"]},
        entities={}, raw_analysis_text="",
    )
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["identity_conflicts"]
    ingredient_sets = [item["label_information"].get("active_or_key_ingredients") for item in merged["source_items"]]
    assert ["Omega-3"] in ingredient_sets
    assert ["咖啡因"] in ingredient_sets
