"""Final Real-LINE Acceptance — Product Verification + Context Correction +
Global Compact Primary Closure。

三個相關的 production 問題，逐一用真正的 production execution path 驗證：

A. 圖片 OCR 把品牌全銜／贈品文字黏進產品品名（例如官方「台糖精選魚油膠囊」，
   OCR 候選卻是「青蓮 台糖 精選魚油 膠囊」），導致嚴格查詢查不到，即使官方
   紀錄確實存在。修正重用既有 Universal Resolver（新增 Tier 5b，見
   knowledge_retrieval/tests/test_release_candidate_r1_universal_retrieval.py
   的 Tier 5b 測試），並確保 image/multimodal finalize 路徑
   （_run_product_retrieval_with_name_variants()）真的會呼叫它，不是只加了
   一個沒被使用的 helper。

B. Recent Analysis Context 存在時，使用者對剛才的 Product Verification
   結果表示不同意（「但是他有出現在官方資料庫當中」）被誤判成一則新的產品
   宣稱，落入語意萃取→Risk Agent→巨大風險報告卡。修正新增
   deterministic 的 Verification Disagreement follow-up guard。

C. REPORT_BUILDERS["general"] 是最後一個還指向 build_risk_report_flex()
   （完整風險報告卡）的意圖，修正改用專屬 compact 卡
   （generate_general_query_report()／build_general_query_flex()），
   generate_demo_report() 本身的風險計分／證據判斷邏輯完全保留。

本輪不修改 Neo4j／TFDA／Supabase 資料或 schema、不修改風險計分邏輯本身、
不新增廣義對話記憶系統、不 hardcode 特定產品／品牌名稱於 production 判斷
分支。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest
from fastapi.testclient import TestClient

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


# ---------------------------------------------------------------------------
# DEFECT A — Product Verification via OCR Superstring Recovery。
# ---------------------------------------------------------------------------


def _official_taisugar_fish_oil_record() -> dict:
    return {
        "record_type": "health_food_permit",
        "product_name": "台糖精選魚油膠囊",
        "matched_product_name": "台糖精選魚油膠囊",
        "applicant": "台灣糖業股份有限公司",
        "license_no": "衛署健食規字第000003號",
        "ingredients": ["魚油"],
    }


def test_defect_a_finalize_path_helper_actually_calls_universal_resolver_when_strict_fails(monkeypatch):
    """核心驗收：_run_product_retrieval_with_name_variants()——真正被
    image/multimodal finalize 路徑使用的查詢函式——必須在嚴格查詢
    （run_product_retrieval，Tier 2/3 forward CONTAINS）全部 not_found 時，
    真的呼叫 run_universal_product_identity_resolution() 做身分回復；只加
    一個沒被任何 production 呼叫端使用的 helper 不算修復完成。
    """
    calls = {"strict": [], "universal": []}

    def _fake_strict(brand_name, product_name):
        calls["strict"].append((brand_name, product_name))
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j"]}

    def _fake_universal(candidates, brand_hint=None):
        calls["universal"].append((tuple(candidates), brand_hint))
        assert "青蓮 台糖 精選魚油 膠囊" in candidates
        return {
            "status": "found", "source": "neo4j_universal",
            "product": _official_taisugar_fish_oil_record(),
            "match_type": "ocr_superstring",
            "candidates": [_official_taisugar_fish_oil_record()],
            "query": {"candidates": candidates, "brand_hint": brand_hint},
        }

    monkeypatch.setattr(main, "run_product_retrieval", _fake_strict)
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal)

    result = main._run_product_retrieval_with_name_variants("台糖", ["青蓮 台糖 精選魚油 膠囊"])

    assert calls["strict"], "嚴格查詢必須先被嘗試（不能跳過既有 Tier 2/3 forward CONTAINS）"
    assert calls["universal"], "嚴格查詢全部 not_found 時，必須真的呼叫 Universal Resolver 做身分回復"
    assert result["status"] == "found"
    assert result["product"]["product_name"] == "台糖精選魚油膠囊"
    assert result["product"]["license_no"] == "衛署健食規字第000003號"


def test_defect_a_universal_resolver_not_called_when_strict_already_found(monkeypatch):
    """反面案例：嚴格查詢已經 found 時，不得畫蛇添足再多呼叫一次 Universal
    Resolver（避免不必要的額外查詢／改變既有已經正確的行為）。
    """
    universal_calls = {"n": 0}

    def _fake_strict(brand_name, product_name):
        return {
            "status": "found", "source": "neo4j",
            "product": {"product_name": product_name, "license_no": "衛署健食字第A00099號"},
            "attempted_sources": ["neo4j"],
        }

    def _fake_universal(candidates, brand_hint=None):
        universal_calls["n"] += 1
        return {"status": "not_found"}

    monkeypatch.setattr(main, "run_product_retrieval", _fake_strict)
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal)

    result = main._run_product_retrieval_with_name_variants("測試品牌", ["測試產品"])
    assert result["status"] == "found"
    assert universal_calls["n"] == 0


def test_defect_a_full_multimodal_finalize_shows_official_record_and_preserves_ocr_observation(monkeypatch):
    """真正的 production execution path：webhook 收圖片（test 便利函式
    _handle_multimodal_image_receipt 模擬 OCR 完成）→「開始分析」finalize
    （_finalize_multimodal_bundle_and_push()，真正呼叫
    _run_product_retrieval_with_name_variants()）→ 最終推播的卡片必須顯示
    官方品名／字號，同時 OCR 觀察到的雜訊文字仍然被保留在 Analysis
    Context（不是被官方名稱蓋掉、憑空消失）。
    """
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))

    def _fake_strict(brand_name, product_name):
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j"]}

    def _fake_universal(candidates, brand_hint=None):
        return {
            "status": "found", "source": "neo4j_universal",
            "product": _official_taisugar_fish_oil_record(),
            "match_type": "ocr_superstring",
            "candidates": [_official_taisugar_fish_oil_record()],
            "query": {"candidates": candidates, "brand_hint": brand_hint},
        }

    monkeypatch.setattr(main, "run_product_retrieval", _fake_strict)
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal)

    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {
            "tool_name": "image_tool", "tool_result": {},
            "analysis_text": "青蓮 台糖 精選魚油 膠囊",
        },
        "combined_semantic_result": {
            "label_information": {
                "product_name": "青蓮 台糖 精選魚油 膠囊",
                "brand_name": "台糖",
                "manufacturer": "台灣糖業股份有限公司",
                "active_or_key_ingredients": ["魚油"],
            },
            "entities": {"products": ["Choice Fish Oil（精選魚油）"], "brands": ["台糖"]},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found", "source": None, "product": None, "attempted_sources": [],
        },
    }
    main._handle_multimodal_image_receipt("u-defect-a", pipeline_result)
    bundle = pmb.get_active_bundle_for_owner("u-defect-a")
    assert bundle is not None

    main._finalize_multimodal_bundle_and_push("u-defect-a", bundle["bundle_id"], "product_query")

    combined_text = " ".join(_flex_text(item[-1]) if item[0] == "flex" else item[1] for item in push_sent)
    assert "台糖精選魚油膠囊" in combined_text
    assert "衛署健食規字第000003號" in combined_text

    recent_context = main._get_recent_analysis_context("u-defect-a")
    assert recent_context is not None
    assert recent_context.get("semantic_product_name") == "青蓮 台糖 精選魚油 膠囊"


# ---------------------------------------------------------------------------
# DEFECT B — Verification Disagreement／Recheck Follow-up。
# ---------------------------------------------------------------------------


def _recent_verification_context(**overrides) -> dict:
    context = {"product_name": "測試魚油膠囊", "brand_name": "測試品牌"}
    context.update(overrides)
    return context


def test_defect_b_disagreement_text_does_not_call_semantic_claim_pipeline(monkeypatch):
    """核心驗收：「但是他有出現在官方資料庫當中」不得被送進語意宣稱萃取／
    Risk Agent，只能觸發 Product Verification 重新核對。
    """
    monkeypatch.setattr(main, "reply_text", lambda token, text: None)
    monkeypatch.setattr(main, "push_text", lambda uid, text: None)

    def _fail_if_semantic(*args, **kwargs):
        raise AssertionError("不得呼叫語意宣稱萃取／Risk Agent pipeline")

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fail_if_semantic)
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    )
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "not_found"},
    )

    handled = main._handle_follow_up_question(
        "u1", "但是他有出現在官方資料庫當中", "token", _FakeBackgroundTasks(),
        _recent_verification_context(),
    )
    assert handled is True


def test_defect_b_recheck_found_clearly_corrects_previous_result(monkeypatch):
    """Final Real-LINE Acceptance Defect 1 更新：這個 context 先前根本沒有
    official_record_found（沒設這個欄位，代表先前查詢確實沒找到），這次
    重新查證找到——這是 Defect 1 定義的狀態 B（先前 not_found、這次
    found），正確措辭是「先前結果不完整」，不是「先前結果不準確」（那個
    措辭現在只保留給狀態 D／C 這類先前本來就 found 卻自相矛盾的情境）。
    """
    monkeypatch.setattr(main, "reply_text", lambda token, text: None)
    pushed = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: pushed.append(text))
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    )
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {
            "status": "found", "product": _official_taisugar_fish_oil_record(),
        },
    )

    handled = main._handle_follow_up_question(
        "u1", "但是他有出現在官方資料庫當中", "token", _FakeBackgroundTasks(),
        _recent_verification_context(product_name="台糖精選魚油膠囊", brand_name="台糖"),
    )
    assert handled is True
    assert len(pushed) == 1
    assert "台糖精選魚油膠囊" in pushed[0]
    assert "衛署健食規字第000003號" in pushed[0]
    assert "不完整" in pushed[0]
    assert "不準確" not in pushed[0]


def test_defect_b_recheck_still_not_found_asks_for_permit_number(monkeypatch):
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

    handled = main._handle_follow_up_question(
        "u1", "但是他有出現在官方資料庫當中", "token", _FakeBackgroundTasks(),
        _recent_verification_context(),
    )
    assert handled is True
    assert len(pushed) == 1
    assert "許可證字號" in pushed[0]
    assert "落差" in pushed[0] or "不一致" in pushed[0]
    # 不得把使用者的查證異議講成一則風險宣稱。
    assert "risk_level" not in pushed[0]
    assert "宣稱" not in pushed[0]


@pytest.mark.parametrize(
    "text",
    ["食藥署有登記", "TFDA查得到", "我有查到官方資料", "官網有這個產品"],
)
def test_defect_b_generic_keyword_combinations_not_hardcoded(monkeypatch, text):
    """規則：不得只 hardcode 單一句子，多種 generic 關鍵字組合都必須觸發。"""
    monkeypatch.setattr(main, "reply_text", lambda token, t: None)
    pushed = []
    monkeypatch.setattr(main, "push_text", lambda uid, t: pushed.append(t))
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    )
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "not_found"},
    )
    handled = main._handle_follow_up_question(
        "u1", text, "token", _FakeBackgroundTasks(), _recent_verification_context(),
    )
    assert handled is True
    assert len(pushed) == 1


def test_defect_b_unrelated_new_question_not_misclassified_as_disagreement():
    """負向控制：真正的新問題（沒有查證異議語意）不得被誤判成這個分支。"""
    assert main._is_verification_disagreement_text("魚油有什麼作用？") is False
    assert main._is_verification_disagreement_text("這個一天吃幾顆？") is False


# ---------------------------------------------------------------------------
# DEFECT C — Global Compact Primary（general 意圖不得再用
# build_risk_report_flex()）＋ Defect B／C 合併的真實對話迴歸。
# ---------------------------------------------------------------------------


def test_defect_c_no_report_builder_primary_uses_build_risk_report_flex():
    assert all(
        entry[1] is not templates.build_risk_report_flex for entry in main.REPORT_BUILDERS.values()
    )


def test_defect_c_general_query_flex_is_compact_no_giant_sections():
    pipeline_result = {
        "combined_semantic_result": {
            "combined_claims": [
                {
                    "claim": {
                        "claim_category": "disease_treatment",
                        "possible_red_flags": ["medical_treatment_claim"],
                        "claim_text": "這個保健品可以治療慢性病",
                    }
                }
            ],
            "entities": {}, "label_information": {},
        },
        "product_retrieval_stage": {
            "status": "not_found", "source": None, "product": None, "attempted_sources": ["supabase"],
        },
    }
    report = report_agent.generate_general_query_report(pipeline_result)
    flex = templates.build_general_query_flex(report)
    text = _flex_text(flex)

    assert "AI 分析摘要" not in text
    assert "本次重點" not in text
    assert "更多分析細節" not in text
    assert report.get("risk_level") == "high"
    assert "謹慎" in text or "風險" in text or "留意" in text


def test_defect_c_general_query_report_keeps_generate_demo_report_risk_computation():
    """Only change presentation/routing：generate_general_query_report() 的
    risk_level／conclusion_text 必須與底層 generate_demo_report() 完全一致
    （只是額外包一層 general_reasons，不重新計分）。
    """
    pipeline_result = {
        "combined_semantic_result": {
            "combined_claims": [
                {
                    "claim": {
                        "claim_category": "disease_treatment",
                        "possible_red_flags": ["medical_treatment_claim"],
                        "claim_text": "This product can cure chronic disease.",
                    }
                }
            ],
        },
        "product_retrieval_stage": {
            "status": "not_found", "source": None, "product": None, "attempted_sources": ["supabase"],
        },
    }
    baseline = report_agent.generate_demo_report(pipeline_result)
    wrapped = report_agent.generate_general_query_report(pipeline_result)
    assert wrapped["risk_level"] == baseline["risk_level"]
    assert wrapped["conclusion_text"] == baseline["conclusion_text"]
    assert "general_reasons" in wrapped


def test_real_conversation_defect_b_and_c_combined_via_webhook(monkeypatch):
    """Ticket 指名的真實對話迴歸：
    product context exists → 「但是他有出現在官方資料庫當中」→ 不得走語意
    風險 pipeline → 不得使用 build_risk_report_flex() → 走 Product
    Verification recheck。
    """
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="u-real", intent="product_query",
        product_name="台糖精選魚油膠囊", brand_name="台糖",
    )
    main._set_recent_analysis("u-real", analysis_id)

    classify_calls = {"n": 0}

    def _spy_classify_intent(text):
        classify_calls["n"] += 1
        return "general"

    def _fail_if_semantic(*args, **kwargs):
        raise AssertionError("Defect B：不得走語意宣稱萃取／Risk Agent pipeline")

    def _fail_if_build_risk_report_flex(report):
        raise AssertionError("Defect C：不得使用 build_risk_report_flex() 當 Primary")

    monkeypatch.setattr(main, "classify_intent", _spy_classify_intent)
    monkeypatch.setattr(main, "analyze_user_text_or_link", _fail_if_semantic)
    monkeypatch.setattr(main, "build_risk_report_flex", _fail_if_build_risk_report_flex)
    monkeypatch.setattr(
        main, "run_product_retrieval",
        lambda brand_name, product_name: {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j"]},
    )
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "found", "product": _official_taisugar_fish_oil_record()},
    )

    replies: list = []
    pushes: list = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: replies.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: replies.append(("flex", alt)))
    monkeypatch.setattr(main, "push_text", lambda uid, text: pushes.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: pushes.append(("flex", alt)))

    _post_callback(monkeypatch, [_text_event("u-real", "但是他有出現在官方資料庫當中")])

    assert classify_calls["n"] == 0, "不得落到 classify_intent()→general 的一般 pipeline"
    assert not any(kind == "flex" for kind, *_ in replies)
    assert not any(kind == "flex" for kind, *_ in pushes)
    combined = " ".join(text for kind, text in replies if kind == "text") + " ".join(
        text for kind, text in pushes if kind == "text"
    )
    assert "台糖精選魚油膠囊" in combined
    assert "衛署健食規字第000003號" in combined
