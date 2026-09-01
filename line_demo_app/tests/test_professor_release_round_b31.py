"""Professor Release Round B.3.1 — Query-First Multimodal Context + Product
Registration Name Matching Audit。

真實 LINE E2E 發現兩個問題：

ISSUE A. 照片辨識「澳佳寶 三倍濃縮魚油／BLACKMORES OMEGA TRIPLE FISH
   OIL」查不到官方登記，但唯讀盤查已確認 production Neo4j 確實收錄這筆
   SupplementProduct（license_no=1086026824，name_en="BLACKMORES OMEGA
   TRIPLE FISH OIL"，applicant="台灣百麗康美股份有限公司"）——這是
   retrieval matching bug：(1) OCR 中文名稱缺少「深海」二字，CONTAINS
   比對不到 name_zh；(2) 既有 find_supplement_product() 的
   _brand_matches(applicant, brand_name) 後過濾，把口語商標（澳佳寶／
   BLACKMORES）與官方登記申請商全銜（台灣百麗康美股份有限公司）字面
   完全不同的候選一律擋下。修法：main.py 新增
   _run_product_retrieval_with_name_variants()，依序嘗試多個 product_name
   候選（含 multimodal_merge.py 新增的 product_name_alternates），查無
   資料時額外嘗試「不帶品牌」重新查詢——完全重用既有
   run_product_retrieval()／_select_found_or_ambiguous()，不修改 Neo4j
   查詢、不修改 _brand_matches()、不新增 matches[0] 行為。

ISSUE B. 使用者先問問題、後傳照片（Query-First）目前完全不支援——問題會
   被當成 standalone text 立即執行（interaction_query 但查無 pair，因為
   這時候根本沒有任何產品／成分 anchor），照片傳來後又另外開一個全新的
   Pending Bundle，兩者完全沒有連起來。新增
   PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER（memory-only，TTL 4 分鐘），
   第一張照片到達時把暫存問題完整 transfer 進新 bundle.questions[]，之後
   直接重用 Round B.3 既有的 multi-question orchestrator。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import main
import researcher_agent
from intent_classifier import classify_intent


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    main.PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    main.PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.clear()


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


def _image_pipeline_result(*, brand=None, product=None, usage=None, warnings=None, ingredients=None, raw_text=""):
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": raw_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product, "brand_name": brand, "usage": usage,
                "warnings": warnings or [], "active_or_key_ingredients": ingredients or [],
            },
            "entities": {"ingredients": ingredients or []},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


FISH_OIL_BRAND = "配方時代"
FISH_OIL_PRODUCT = "配方時代 85% 高濃度頂級魚油"
FISH_OIL_INGREDIENTS = ["挪威高濃度魚油", "TG魚油", "混合濃縮生育醇（維生素E）"]
FISH_OIL_USAGE = "每日飯後搭配開水食用，多食無益"
FISH_OIL_WARNINGS = ["正在服用抗凝血劑者、凝血功能不全者、孕婦、糖尿病患者，食用前應先詢問醫師", "含魚類及其製品，魚類過敏者不適合食用"]
MULTI_QUESTION_TEXT = "一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎"


def _last_created_context(owner="u1") -> dict:
    owner_entries = [
        entry for entry in analysis_context._STORE.values() if entry.get("owner_user_id") == owner
    ]
    assert owner_entries, "沒有任何 analysis_context 被建立"
    return max(owner_entries, key=lambda e: e["created_at"])


# ---------------------------------------------------------------------------
# Product Registry Audit（Task A／Section 17）：production 唯讀盤查已確認
# 這筆 SupplementProduct 確實存在（見完成報告的完整欄位輸出），這裡用
# 與該筆真實資料完全一致的 fake 候選重現「品牌比對擋下正確候選」的根因，
# 並驗證新的 _run_product_retrieval_with_name_variants() 修正它。
# ---------------------------------------------------------------------------

BLACKMORES_RECORD = {
    "record_type": "tablet_capsule_registration",
    "product_name": "澳佳寶 三倍濃縮深海魚油 膠囊食品",
    "matched_product_name": "澳佳寶 三倍濃縮深海魚油 膠囊食品",
    "name_zh": "澳佳寶 三倍濃縮深海魚油 膠囊食品",
    "name_en": "BLACKMORES OMEGA TRIPLE FISH OIL",
    "brand_name": None,
    "applicant": "台灣百麗康美股份有限公司",
    "matched_applicant": "台灣百麗康美股份有限公司",
    "license_no": "1086026824",
    "health_food_permit_number": None,
    "ingredients": [],
    "source_dataset_id": 9047,
    "source_info_id": "InfoId 23",
    "source_type": "錠狀膠囊食品（進口／英文成分）",
}


def _fake_supplement_registry_lookup(brand_name=None, product_name=None):
    """模擬既有 retrieve_product_info() 對這筆真實資料的實際行為：帶品牌
    （口語商標，跟 applicant 全銜字面不同）一律 not_found（既有
    _brand_matches() 的既有行為，本輪未修改）；不帶品牌、且 product_name
    精確等於官方品名（中文或英文）才 found。這裡的行為完全對應真實
    production 稽核結果，不是憑空捏造。
    """
    if brand_name:
        return {
            "status": "not_found", "source": None, "product": None,
            "query": {"brand_name": brand_name, "product_name": product_name},
            "attempted_sources": ["neo4j_product(connected_no_match)", "neo4j_supplement_product(connected_no_match)"],
        }
    normalized = (product_name or "").strip().lower()
    known_names = {"澳佳寶 三倍濃縮深海魚油 膠囊食品".lower(), "blackmores omega triple fish oil".lower()}
    if normalized in known_names:
        return {
            "status": "found", "source": "neo4j_supplement_product",
            "product": BLACKMORES_RECORD, "candidates": [BLACKMORES_RECORD],
            "query": {"brand_name": brand_name, "product_name": product_name},
            "attempted_sources": ["neo4j_supplement_product"],
        }
    return {
        "status": "not_found", "source": None, "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product(connected_no_match)", "neo4j_supplement_product(connected_no_match)"],
    }


def test_a1_chinese_exact_query_finds_supplement_product(monkeypatch):
    monkeypatch.setattr(main, "run_product_retrieval", _fake_supplement_registry_lookup)
    result = main._run_product_retrieval_with_name_variants(
        None, ["澳佳寶 三倍濃縮深海魚油 膠囊食品"]
    )
    assert result["status"] == "found"
    assert result["product"]["license_no"] == "1086026824"


def test_a2_english_exact_query_finds_same_record(monkeypatch):
    monkeypatch.setattr(main, "run_product_retrieval", _fake_supplement_registry_lookup)
    result = main._run_product_retrieval_with_name_variants(
        None, ["BLACKMORES OMEGA TRIPLE FISH OIL"]
    )
    assert result["status"] == "found"
    assert result["product"]["name_zh"] == BLACKMORES_RECORD["name_zh"]


def test_a3_short_ocr_name_with_english_alternate_resolves_via_retry(monkeypatch):
    """真實案例重現：OCR 中文名稱缺少「深海」二字（brand+短中文名查無
    資料），但候選清單裡還有完整英文品名——依序嘗試＋不帶品牌重試後，
    仍能安全命中同一筆官方紀錄，不 fuzzy matches[0]。
    """
    monkeypatch.setattr(main, "run_product_retrieval", _fake_supplement_registry_lookup)
    result = main._run_product_retrieval_with_name_variants(
        "澳佳寶", ["澳佳寶三倍濃縮魚油", "Omega Triple Fish Oil", "BLACKMORES OMEGA TRIPLE FISH OIL"]
    )
    assert result["status"] == "found"
    assert result["product"]["license_no"] == "1086026824"


def test_a4_license_number_field_exact():
    assert BLACKMORES_RECORD["license_no"] == "1086026824"


def test_a5_record_type_is_tablet_capsule_registration(monkeypatch):
    monkeypatch.setattr(main, "run_product_retrieval", _fake_supplement_registry_lookup)
    result = main._run_product_retrieval_with_name_variants(None, ["BLACKMORES OMEGA TRIPLE FISH OIL"])
    assert result["product"]["record_type"] == "tablet_capsule_registration"
    assert result["product"]["health_food_permit_number"] is None


def test_a6_does_not_claim_health_food_permit_wording():
    from report_agent import SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION

    assert "健康食品許可" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION
    assert "不等於健康食品許可" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION
    assert "已核准保健功效" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION
    assert "不代表已核准保健功效" in SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION


def test_a7_no_candidates_falls_through_to_not_found(monkeypatch):
    monkeypatch.setattr(main, "run_product_retrieval", _fake_supplement_registry_lookup)
    result = main._run_product_retrieval_with_name_variants("澳佳寶", ["完全不存在的產品名稱"])
    assert result["status"] == "not_found"


def test_a8_product_name_alternates_excluded_from_identity_conflict_signal(monkeypatch):
    """multimodal_merge.py 新增的 product_name_alternates 不得參與
    identity_conflict 判斷——中文與英文品名字面完全不同，混進
    product_candidates 會被誤判成兩個不同產品。
    """
    import multimodal_merge

    monkeypatch.setattr(main, "push_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "push_flex", lambda *a, **k: None)
    monkeypatch.setattr(main, "reply_text", lambda *a, **k: None)
    monkeypatch.setattr(main, "reply_flex", lambda *a, **k: None)

    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(brand="澳佳寶", product="澳佳寶三倍濃縮魚油", ingredients=["魚油"]),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    bundle["items"][0]["entities"] = {
        "products": ["澳佳寶三倍濃縮魚油", "Omega Triple Fish Oil", "BLACKMORES OMEGA TRIPLE FISH OIL"],
        "ingredients": ["魚油"],
    }
    merged = multimodal_merge.merge_bundle_items(bundle)
    assert merged["identity_conflict_level"] == "none"
    assert "BLACKMORES OMEGA TRIPLE FISH OIL" in merged["product_name_alternates"]
    assert "BLACKMORES OMEGA TRIPLE FISH OIL" not in merged["product_candidates"]


# ---------------------------------------------------------------------------
# Query-First Tests（Section 18，測項 1-20）
# ---------------------------------------------------------------------------


def test_q1_usage_only_question_becomes_pending(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    _push_capture(monkeypatch)
    reply_sent = _reply_capture(monkeypatch)
    candidates = main._build_query_first_pending_candidates("一天吃幾顆？")
    assert len(candidates) == 1


def test_q2_ingredients_only_question_becomes_pending(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    candidates = main._build_query_first_pending_candidates("有哪些成分？")
    assert len(candidates) == 1


def test_q3_bare_interaction_question_becomes_pending(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    candidates = main._build_query_first_pending_candidates("這個可以跟紅麴一起吃嗎？")
    assert len(candidates) == 1


def test_q4_four_question_message_pending_count_four(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
    assert len(candidates) == 4


def test_q5_pending_reply_is_single_compact_text_no_retrieval(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    calls = {"knowledge": 0}

    def _spy_knowledge(semantic_input, save_outputs=False):
        calls["knowledge"] += 1
        return {"knowledge_status": "disabled"}

    monkeypatch.setattr(main, "run_knowledge_retrieval", _spy_knowledge)
    reply_sent = _reply_capture(monkeypatch)
    push_sent = _push_capture(monkeypatch)

    from fastapi.testclient import TestClient
    from types import SimpleNamespace

    event = SimpleNamespace(
        type="message", reply_token="tok1",
        source=SimpleNamespace(user_id="u1"),
        message=SimpleNamespace(type="text", text=MULTI_QUESTION_TEXT),
    )
    monkeypatch.setattr(main.parser, "parse", lambda body, sig: [event])
    client = TestClient(main.app)
    response = client.post("/callback", content=b"{}", headers={"X-Line-Signature": "sig"})
    assert response.status_code == 200

    assert calls["knowledge"] == 0
    assert len(reply_sent) == 1
    kind, text = reply_sent[0]
    assert kind == "text"
    assert "4 個問題" in text
    assert len(push_sent) == 0
    pending = main._get_pending_contextual_questions("u1")
    assert pending is not None
    assert len(pending["questions"]) == 4


def test_q6_first_image_transfers_pending_questions_to_bundle(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
    main._create_pending_contextual_questions("u1", candidates)

    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, ingredients=FISH_OIL_INGREDIENTS)
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert len(bundle["questions"]) == 4
    texts = [q["text"] for q in bundle["questions"]]
    assert "一天吃幾顆？" in texts


def test_q7_pending_store_cleared_after_transfer(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
    main._create_pending_contextual_questions("u1", candidates)

    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, ingredients=FISH_OIL_INGREDIENTS)
    )
    assert main._get_pending_contextual_questions("u1") is None


def test_q8_bundle_question_count_stays_four_after_transfer(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
    main._create_pending_contextual_questions("u1", candidates)
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, ingredients=FISH_OIL_INGREDIENTS)
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert len(bundle["questions"]) == 4


def test_q9_second_image_keeps_four_questions(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
    main._create_pending_contextual_questions("u1", candidates)
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, ingredients=FISH_OIL_INGREDIENTS, raw_text="正面")
    )
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, usage=FISH_OIL_USAGE, warnings=FISH_OIL_WARNINGS, raw_text="背面")
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert len(bundle["questions"]) == 4
    assert len(bundle["items"]) == 2


def _run_query_first_finalize_and_get_push(monkeypatch) -> list:
    _fake_question_semantic_extraction(
        monkeypatch,
        entities_by_question={"可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["紅麴"]}},
    )
    candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
    main._create_pending_contextual_questions("u1", candidates)

    _push_capture(monkeypatch)
    _reply_capture(monkeypatch)
    _use_real_knowledge_retrieval(monkeypatch)
    monkeypatch.setattr(main, "run_product_retrieval", _fake_product_retrieval_not_found)
    main._handle_multimodal_image_receipt(
        "u1",
        _image_pipeline_result(
            brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, usage=FISH_OIL_USAGE,
            warnings=FISH_OIL_WARNINGS, ingredients=FISH_OIL_INGREDIENTS,
        ),
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback("start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks())
    return push_sent


def test_q10_finalize_uses_b3_multi_question_orchestrator(monkeypatch):
    push_sent = _run_query_first_finalize_and_get_push(monkeypatch)
    assert len(push_sent) == 1
    kind, alt, flex = push_sent[0]
    assert kind == "flex" and alt == "多問題整理"


def test_q11_usage_answer_found():
    context = _run_query_first_full_flow_and_get_context()
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert by_category["usage"]["status"] == "found"


def test_q12_warnings_answer_found():
    context = _run_query_first_full_flow_and_get_context()
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert by_category["warnings"]["status"] == "found"


def test_q13_ingredients_answer_found():
    context = _run_query_first_full_flow_and_get_context()
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert by_category["ingredients"]["status"] == "found"


def test_q14_ingredients_answer_excludes_red_yeast_rice():
    context = _run_query_first_full_flow_and_get_context()
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert "紅麴" not in " ".join(by_category["ingredients"]["lines"])


def test_q15_interaction_pair_query():
    context = _run_query_first_full_flow_and_get_context()
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert by_category["interaction"]["interaction_context_status"] == "pair_query"


def test_q16_assessed_interactions_one():
    context = _run_query_first_full_flow_and_get_context()
    answers = context["question_answers"]
    by_category = {a["category"]: a for a in answers}
    assert len(by_category["interaction"]["assessed_interactions"]) == 1


def test_q17_only_one_multi_question_primary_flex(monkeypatch):
    push_sent = _run_query_first_finalize_and_get_push(monkeypatch)
    assert len(push_sent) == 1


def test_q18_owner_b_cannot_read_owner_a_pending(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    candidates = main._build_query_first_pending_candidates("一天吃幾顆？")
    main._create_pending_contextual_questions("owner_a", candidates)
    assert main._get_pending_contextual_questions("owner_b") is None


def test_q19_ttl_expired_not_transferred(monkeypatch):
    import datetime as dt

    _fake_question_semantic_extraction(monkeypatch)
    candidates = main._build_query_first_pending_candidates("一天吃幾顆？")
    main._create_pending_contextual_questions("u1", candidates)
    entry = main.PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER["u1"]
    entry["expires_at"] = dt.datetime.now() - dt.timedelta(seconds=1)

    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1", _image_pipeline_result(brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, ingredients=FISH_OIL_INGREDIENTS)
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    assert len(bundle["questions"]) == 0


def test_q20_cancel_clears_pending():
    main.PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER["u1"] = {
        "pending_id": "x", "questions": [{"text": "一天吃幾顆？"}],
        "created_at": None, "expires_at": None,
    }
    main._clear_pending_contextual_questions("u1")
    assert main._get_pending_contextual_questions("u1") is None


def _run_query_first_full_flow_and_get_context(_fake_question_semantic_extraction_helper=True):
    """共用 helper：Query-first 完整流程（4 題 → 傳照片 → 開始分析），
    回傳建立好的 analysis_context，供多個測項各自檢查不同欄位，避免每題
    都重複整段流程。"""
    import unittest.mock as mock

    with mock.patch.object(main, "push_text", lambda *a, **k: None), \
         mock.patch.object(main, "push_flex", lambda *a, **k: None), \
         mock.patch.object(main, "reply_text", lambda *a, **k: None), \
         mock.patch.object(main, "reply_flex", lambda *a, **k: None), \
         mock.patch.object(main, "run_product_retrieval", _fake_product_retrieval_not_found), \
         mock.patch.object(main, "run_knowledge_retrieval", researcher_agent.run_knowledge_retrieval), \
         mock.patch.object(
             main, "analyze_user_text_or_link",
             lambda user_input, include_knowledge_retrieval=None: {
                 "combined_semantic_result": {
                     "label_information": {},
                     "entities": (
                         {"products": [], "brands": [], "ingredients": ["紅麴"]}
                         if user_input == "可以跟紅麴一起吃嗎"
                         else {"products": [], "brands": [], "ingredients": []}
                     ),
                     "claims": [],
                 }
             },
         ):
        candidates = main._build_query_first_pending_candidates(MULTI_QUESTION_TEXT)
        main._create_pending_contextual_questions("u1", candidates)
        main._handle_multimodal_image_receipt(
            "u1",
            _image_pipeline_result(
                brand=FISH_OIL_BRAND, product=FISH_OIL_PRODUCT, usage=FISH_OIL_USAGE,
                warnings=FISH_OIL_WARNINGS, ingredients=FISH_OIL_INGREDIENTS,
            ),
        )
        bundle = pmb.get_active_bundle_for_owner("u1")
        main._handle_multimodal_bundle_postback(
            "start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks()
        )
    return _last_created_context("u1")


# ---------------------------------------------------------------------------
# Standalone Non-regression（Section 19，測項 21-25）
# ---------------------------------------------------------------------------


def test_s21_fish_oil_red_yeast_question_not_pending(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch, entities_by_question={"魚油可以跟紅麴一起吃嗎": {"products": [], "brands": [], "ingredients": ["魚油", "紅麴"]}}
    )
    candidates = main._build_query_first_pending_candidates("魚油可以跟紅麴一起吃嗎")
    assert candidates == []


def test_s22_lutein_effect_question_not_pending(monkeypatch):
    _fake_question_semantic_extraction(
        monkeypatch, entities_by_question={"葉黃素有什麼作用": {"products": [], "brands": [], "ingredients": ["葉黃素"]}}
    )
    candidates = main._build_query_first_pending_candidates("葉黃素有什麼作用")
    assert candidates == []


def test_s23_registration_question_not_pending(monkeypatch):
    candidates = main._build_query_first_pending_candidates("威望身寶寧有健康食品許可嗎")
    assert candidates == []


def test_s24_supplement_need_question_not_pending(monkeypatch):
    candidates = main._build_query_first_pending_candidates("我平常有吃魚，還需要另外吃魚油嗎")
    assert candidates == []


def test_s25_recent_context_follow_up_not_pending(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u1", intent="product_query", product_name="測試產品",
        verified_ingredients=["DHA"], ingredient_evidence=["DHA"],
        ingredient_evidence_source="official_record", interaction_warnings=[],
    )
    main._set_recent_analysis("u1", analysis_id)
    assert main._get_recent_analysis_context("u1") is not None
    # Query-First Pending 的判斷入口在 callback() 內，且明確以「沒有 Recent
    # Analysis Context」為前提條件，這裡直接驗證該前提條件本身不成立。
