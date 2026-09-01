"""Final Real-LINE Acceptance — Conversation State + Evidence Provenance
Closure。

三個相關的 production 問題，逐一用真正的 production execution path 驗證：

DEFECT 1：Verification Disagreement／Recheck follow-up（見 main.py
_run_follow_up_verification_recheck_and_push()）過去只要重新查證
status=="found" 就無條件說「先前結果不準確，這裡幫你更正」，即使先前其實
已經正確找到同一筆官方紀錄（雅芳康采紅麴膠囊，衛署健食規字第000010號）。
本輪修正必須比較「先前查詢結果」與「這次查詢結果」，依四種狀態
（A 確認一致／B 允許更正／C 不同紀錄不自動更正／D 不覆蓋先前 found）給出
對應措辭。

DEFECT 2：Recent Analysis Context 存在時，使用者說「我不太懂」這類要求
換句話說的澄清請求，過去完全沒有被辨識出來，一路 fall through 到一般
pipeline，多跑一次不必要的語意萃取／Interaction Retrieval，最後給「資訊
不足，請補充照片」這種答非所問的結果。本輪新增 deterministic 的 Recent
Analysis Clarification Guard，直接用既有 context 換句話說，不重新查詢。

DEFECT 3：使用者上傳零售頁面截圖（例如 iOPEN Mall 商品頁）時，OCR 內容被
無條件標成「產品包裝辨識」／「查看完整標示」，讓使用者誤以為這是官方包裝
標示證據。本輪新增 evidence_source_type 判斷（見
report_agent.resolve_evidence_source_type()），依實際內容類型顯示對應的
中性標籤，官方產品資料本身（若有找到）仍然分開顯示。

本輪不修改 Neo4j／TFDA／Supabase 資料或 schema、不修改風險計分邏輯本身、
不重新設計 Image Domain Gate／魚油×紅麴 interaction／台糖精選魚油 noisy
name recovery／Compact Primary 架構。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest
from fastapi.testclient import TestClient
from types import SimpleNamespace

import analysis_context
import pending_multimodal_bundle as pmb
import main
import report_agent
import templates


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


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


class _FailingBackgroundTasks:
    """Defect 2 用：證明澄清請求完全不需要背景工作（同步立即回覆），一旦
    真的呼叫 add_task 就代表誤走了需要查詢/背景執行的分支。"""

    def add_task(self, func, *args, **kwargs):
        raise AssertionError("Recent Analysis Clarification 不應該排程任何背景工作")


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


def _flex_button_labels(flex: dict) -> list[str]:
    labels: list[str] = []

    def _walk(node):
        if isinstance(node, dict):
            if node.get("type") == "button":
                label = (node.get("action") or {}).get("label")
                if label:
                    labels.append(label)
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(flex)
    return labels


def _text_event(user_id: str, text: str, reply_token: str = "reply-token-1"):
    return SimpleNamespace(
        type="message", reply_token=reply_token,
        source=SimpleNamespace(user_id=user_id),
        message=SimpleNamespace(type="text", text=text),
    )


def _post_callback(monkeypatch, events: list):
    monkeypatch.setattr(main.parser, "parse", lambda body, sig: events)
    client = TestClient(main.app)
    response = client.post("/callback", content=b"{}", headers={"X-Line-Signature": "sig"})
    assert response.status_code == 200


def _fail_if_called(name):
    def _inner(*args, **kwargs):
        raise AssertionError(f"{name} 不應該被呼叫")
    return _inner


def _recent_context(**overrides) -> dict:
    context = {"product_name": "測試魚油膠囊", "brand_name": "測試品牌"}
    context.update(overrides)
    return context


# ---------------------------------------------------------------------------
# DEFECT 1 — Verification Recheck 必須比較先前／這次結果，而不是無條件
# 「found 就等於更正」。
# ---------------------------------------------------------------------------

_YAFANG_RECORD = {
    "record_type": "health_food_permit",
    "product_name": "雅芳康采紅麴膠囊",
    "license_no": "衛署健食規字第000010號",
}


def test_defect1_state_a_previous_found_new_found_same_record_confirms_not_corrects(monkeypatch):
    """狀態 A：先前已經正確找到、這次重新查證找到同一筆——必須說「確認一致」，
    不能說「先前不準確／幫你更正」。"""
    monkeypatch.setattr(main, "reply_text", lambda token, text: None)
    pushed = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: pushed.append(text))
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "found", "product": dict(_YAFANG_RECORD)},
    )

    context = _recent_context(
        product_name="雅芳康采紅麴膠囊", brand_name="雅芳",
        official_record_found=True,
        verified_official_product_name="雅芳康采紅麴膠囊",
        verified_official_license_no="衛署健食規字第000010號",
        verified_official_record_type="health_food_permit",
    )
    handled = main._handle_follow_up_question(
        "u1", "他有出現在官方資料上嗎？", "token", _FakeBackgroundTasks(), context,
    )
    assert handled is True
    assert len(pushed) == 1
    assert "雅芳康采紅麴膠囊" in pushed[0]
    assert "衛署健食規字第000010號" in pushed[0]
    assert "確認" in pushed[0] or "一致" in pushed[0]
    assert "不準確" not in pushed[0]
    assert "更正" not in pushed[0]
    assert "不完整" not in pushed[0]


def test_defect1_state_c_previous_found_new_found_different_record_not_auto_corrected(monkeypatch):
    """狀態 C：先前找到紀錄 A、這次找到紀錄 B——不同一筆，不可以自動判定為
    更正，必須回覆歧異／待確認訊息，兩個名稱都要出現讓使用者自行判斷。"""
    monkeypatch.setattr(main, "reply_text", lambda token, text: None)
    pushed = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: pushed.append(text))
    other_record = {
        "record_type": "health_food_permit",
        "product_name": "雅芳康采紅麴膠囊加強錠",
        "license_no": "衛署健食規字第000099號",
    }
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "found", "product": dict(other_record)},
    )

    context = _recent_context(
        product_name="雅芳康采紅麴膠囊", brand_name="雅芳",
        official_record_found=True,
        verified_official_product_name="雅芳康采紅麴膠囊",
        verified_official_license_no="衛署健食規字第000010號",
        verified_official_record_type="health_food_permit",
    )
    handled = main._handle_follow_up_question(
        "u1", "他有出現在官方資料上嗎？", "token", _FakeBackgroundTasks(), context,
    )
    assert handled is True
    assert len(pushed) == 1
    assert "雅芳康采紅麴膠囊" in pushed[0]
    assert "雅芳康采紅麴膠囊加強錠" in pushed[0]
    assert "不是同一筆" in pushed[0]
    # 不得無條件說「更正」——這是歧異，不是確定的更正。
    assert "先前的查詢結果不準確" not in pushed[0]


def test_defect1_state_d_previous_found_new_not_found_does_not_overwrite(monkeypatch):
    """狀態 D：先前找到、這次卻沒找到——不得覆蓋先前已經找到的結果，必須
    誠實說明兩次結果不一致，不能給出「這項產品沒有官方紀錄」這種武斷結論。"""
    monkeypatch.setattr(main, "reply_text", lambda token, text: None)
    pushed = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: pushed.append(text))
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    )
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "not_found"},
    )

    context = _recent_context(
        product_name="雅芳康采紅麴膠囊", brand_name="雅芳",
        official_record_found=True,
        verified_official_product_name="雅芳康采紅麴膠囊",
        verified_official_license_no="衛署健食規字第000010號",
        verified_official_record_type="health_food_permit",
    )
    handled = main._handle_follow_up_question(
        "u1", "他有出現在官方資料上嗎？", "token", _FakeBackgroundTasks(), context,
    )
    assert handled is True
    assert len(pushed) == 1
    assert "雅芳康采紅麴膠囊" in pushed[0]
    assert "不一致" in pushed[0]
    # 不得直接說「沒有找到官方紀錄」這種蓋掉先前 found 結果的武斷句子。
    assert "還是沒有找到" not in pushed[0]


def test_defect1_canonical_equality_uses_license_no_not_raw_text():
    """canonical equality 必須優先用許可證字號比對，不是只比對名稱字面。"""
    previous = {"product_name": "雅芳康采紅麴膠囊", "license_no": "衛署健食規字第000010號", "record_type": "health_food_permit"}
    same_license_diff_display = {"product_name": "雅芳 康采 紅麴 膠囊", "license_no": "衛署健食規字第000010號"}
    assert main._is_same_canonical_official_record(previous, same_license_diff_display) is True

    same_name_diff_license = {"product_name": "雅芳康采紅麴膠囊", "license_no": "衛署健食規字第999999號"}
    assert main._is_same_canonical_official_record(previous, same_name_diff_license) is False


# ---------------------------------------------------------------------------
# DEFECT 2 — Recent Analysis Clarification Guard（「我不太懂」）。
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["我不太懂", "看不懂", "什麼意思", "可以簡單一點嗎", "可以說簡單一點嗎", "所以呢", "這代表什麼"],
)
def test_defect2_clarification_phrases_detected(text):
    assert main._is_recent_context_clarification_text(text) is True


@pytest.mark.parametrize("text", ["魚油有什麼作用？", "這個一天吃幾顆？", "紅麴的功效是什麼"])
def test_defect2_unrelated_questions_not_misclassified(text):
    assert main._is_recent_context_clarification_text(text) is False


def test_defect2_handler_explains_found_record_without_any_retrieval(monkeypatch):
    """核心驗收：「我不太懂」不得重新查詢任何資料、不得排程任何背景工作，
    只用既有 context 換句話說，同步立即回覆。"""
    replied = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replied.append(text))
    monkeypatch.setattr(main, "run_product_retrieval", _fail_if_called("run_product_retrieval"))
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution", _fail_if_called("run_universal_product_identity_resolution")
    )
    monkeypatch.setattr(main, "run_knowledge_retrieval", _fail_if_called("run_knowledge_retrieval"))
    monkeypatch.setattr(main, "analyze_user_text_or_link", _fail_if_called("analyze_user_text_or_link"))

    context = _recent_context(
        product_name="雅芳康采紅麴膠囊",
        official_record_found=True,
        verified_official_product_name="雅芳康采紅麴膠囊",
        verified_official_license_no="衛署健食規字第000010號",
        verified_official_record_type="health_food_permit",
    )
    handled = main._handle_follow_up_question(
        "u1", "我不太懂", "token", _FailingBackgroundTasks(), context,
    )
    assert handled is True
    assert len(replied) == 1
    assert "衛署健食規字第000010號" in replied[0]
    # 不得回答「資訊不足，請補充照片」這種答非所問的內容。
    assert "資訊不足" not in replied[0]
    assert "補充完整" not in replied[0]


def test_defect2_handler_falls_back_to_insufficient_when_context_genuinely_lacks_evidence(monkeypatch):
    """例外：真的沒有官方紀錄、也沒有交互作用結果可以換句話說時，才允許
    請使用者補充照片——這不是「一律不能問」，是「只有真的不足時才能問」。
    """
    replied = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replied.append(text))
    context = _recent_context(official_record_found=False)
    handled = main._handle_follow_up_question(
        "u1", "我不太懂", "token", _FailingBackgroundTasks(), context,
    )
    assert handled is True
    assert len(replied) == 1
    assert replied[0] == main.RECENT_CONTEXT_CLARIFICATION_INSUFFICIENT_TEXT


def test_defect2_full_callback_production_path_skips_semantic_and_research_pipeline(monkeypatch):
    """Ticket 要求：透過真正的 /callback production entry 證明「我不太懂」
    不會啟動語意萃取／Product Retrieval／Interaction Retrieval。"""
    monkeypatch.setattr(main, "analyze_user_text_or_link", _fail_if_called("analyze_user_text_or_link"))
    monkeypatch.setattr(main, "run_product_retrieval", _fail_if_called("run_product_retrieval"))
    monkeypatch.setattr(main, "run_knowledge_retrieval", _fail_if_called("run_knowledge_retrieval"))

    replied = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replied.append(text))
    monkeypatch.setattr(main, "push_text", _fail_if_called("push_text"))
    monkeypatch.setattr(main, "push_flex", _fail_if_called("push_flex"))
    monkeypatch.setattr(main, "reply_flex", _fail_if_called("reply_flex"))

    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u-defect2",
        intent="product_query",
        product_name="雅芳康采紅麴膠囊",
        brand_name="雅芳",
        official_record_found=True,
        verified_official_product_name="雅芳康采紅麴膠囊",
        verified_official_license_no="衛署健食規字第000010號",
        verified_official_record_type="health_food_permit",
    )
    main._set_recent_analysis("u-defect2", analysis_id)

    _post_callback(monkeypatch, [_text_event("u-defect2", "我不太懂")])

    assert len(replied) == 1
    assert "衛署健食規字第000010號" in replied[0]


# ---------------------------------------------------------------------------
# DEFECT 3 — Evidence Provenance：零售頁面截圖不得標成「產品包裝辨識」／
# 「查看完整標示」。
# ---------------------------------------------------------------------------

_GMADP_IOPEN_RAW_TEXT = (
    "iOPEN Mall\n店家選物\nGMADP®乳酸菌口含錠\n加入收藏\n補貨中\n購物車\n賣家中心"
)

_GMADP_OFFICIAL_RECORD = {
    "record_type": "tablet_capsule_registration",
    "product_name": "GMADP®乳酸菌口含錠",
    "matched_product_name": "GMADP®乳酸菌口含錠",
    "applicant": "測試生技股份有限公司",
    "license_no": "衛署食字第X00000號",
    "ingredients": ["乳酸菌"],
    "source_dataset_id": "info_tablet_capsule",
}


def _iopen_merged_stage() -> dict:
    return {
        "merged_product_identity": "GMADP®乳酸菌口含錠",
        "merged_brand_identity": None,
        "ingredients": ["乳酸菌"],
        "active_or_key_ingredients": ["乳酸菌"],
        "usage": None,
        "net_content": None,
        "warnings": [],
        "allergens": [],
        "product_candidates": ["GMADP®乳酸菌口含錠"],
        "brand_candidates": [],
        "claims": [],
        "identity_conflicts": [],
        "question_text": None,
        "bundle_id": "test-bundle-iopen",
        "source_items": [
            {
                "source_index": 0,
                "raw_analysis_text": _GMADP_IOPEN_RAW_TEXT,
                "label_information": {"product_name": "GMADP®乳酸菌口含錠"},
            }
        ],
    }


def test_defect3_resolver_classifies_iopen_screenshot_as_retailer_page():
    pipeline_result = main._build_pipeline_result_from_merged_stage(_iopen_merged_stage())
    assert report_agent.resolve_evidence_source_type(pipeline_result) == "retailer_page"


def test_defect3_resolver_still_classifies_real_package_photo_as_physical_package():
    """反面控制：真正的包裝照片（沒有零售頁面訊號）必須維持
    physical_package，不得被本次修正誤傷。"""
    merged = _iopen_merged_stage()
    merged["source_items"] = [
        {
            "source_index": 0,
            "raw_analysis_text": "營養標示 成分 乳酸菌 每份 建議用量 保存期限",
            "label_information": {"product_name": "GMADP®乳酸菌口含錠"},
        }
    ]
    pipeline_result = main._build_pipeline_result_from_merged_stage(merged)
    assert report_agent.resolve_evidence_source_type(pipeline_result) == "physical_package"


def test_defect3_taisugar_noisy_name_recovery_contract_still_physical_package():
    """不得修改的既有 contract：台糖精選魚油 noisy-name OCR 內容不能因為
    本次新增的來源分類被誤判成非包裝內容。"""
    merged = _iopen_merged_stage()
    merged["merged_product_identity"] = "台糖精選魚油膠囊"
    merged["source_items"] = [
        {
            "source_index": 0,
            "raw_analysis_text": "青蓮 台糖 精選魚油 膠囊 營養標示 成分",
            "label_information": {"product_name": "青蓮 台糖 精選魚油 膠囊"},
        }
    ]
    pipeline_result = main._build_pipeline_result_from_merged_stage(merged)
    assert report_agent.resolve_evidence_source_type(pipeline_result) == "physical_package"


def test_defect3_iopen_screenshot_full_production_path_official_record_separate_from_retailer_label(monkeypatch):
    """核心驗收（真實案例形狀的完整 production path）：
    - Product Verification 仍然可以成功找到官方紀錄。
    - 官方紀錄與零售頁面觀察分開顯示。
    - 來源標籤說明這是商品頁面辨識內容，不是產品包裝辨識。
    - Primary 卡不得出現「查看完整標示」按鈕，改用中性的「查看辨識內容」。
    """
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {
            "status": "found", "source": "neo4j", "product": dict(_GMADP_OFFICIAL_RECORD),
            "attempted_sources": ["neo4j"],
        },
    )
    monkeypatch.setattr(
        main, "run_knowledge_retrieval",
        lambda semantic_input, save_outputs=False: {"knowledge_status": "disabled", "interaction_results": []},
    )

    pipeline_result = main._build_pipeline_result_from_merged_stage(_iopen_merged_stage())
    assert pipeline_result["product_retrieval_stage"]["status"] == "found"

    kind, alt_text, flex_content = main._build_outgoing_message(pipeline_result, "product_query", "u-iopen")
    assert kind == "flex"

    report_text = _flex_text(flex_content)
    button_labels = _flex_button_labels(flex_content)

    # 官方紀錄確實有查到（產品名稱／許可字號有出現在卡片上）。
    assert "GMADP" in report_text or "乳酸菌口含錠" in report_text

    # 按鈕措辭：不得是「查看完整標示」，必須是中性的「查看辨識內容」。
    assert "查看完整標示" not in button_labels
    assert "查看辨識內容" in button_labels

    # 「查看資料來源」延伸內容：來源標籤必須是商品頁面辨識內容，不是
    # 產品包裝辨識；官方產品資料（若有）與這段零售頁面觀察分開顯示。
    context = main._get_recent_analysis_context("u-iopen")
    assert context is not None
    assert context.get("evidence_source_type") == "retailer_page"
    sections = main._build_evidence_source_sections(context)
    sections_text = "\n".join(sections)
    assert "商品頁面辨識內容" in sections_text
    assert "產品包裝辨識" not in sections_text
    # 官方產品資料區塊（若存在）必須是獨立區塊，不能跟零售頁面觀察混在
    # 同一段落裡。
    if "官方產品資料" in sections_text:
        official_section = next(s for s in sections if "官方產品資料" in s)
        assert "商品頁面辨識內容" not in official_section
