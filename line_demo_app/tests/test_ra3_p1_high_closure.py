"""RA-3 Final Acceptance P1-high Closure — 兩個 Final Real-LINE Acceptance
稽核發現的 deterministic 缺陷，皆透過真正的 production execution path 驗證
（不是重新建構已經加工好的 fixture 繞過問題本身）。

Defect 1：_format_interaction_items() 把 reason_mechanism 併進 description
後就丟棄了 reason_mechanism 這個 key 本身，導致 Information Gain Gate
（report_agent.has_meaningful_interaction_detail() / templates.
_has_meaningful_interaction_detail()）永遠讀到空字串，「查看判斷依據」按鈕
在有真實 reason_mechanism 的高風險交互作用（魚油×紅麴）上反而消失。

Defect 2：main.py::_resolve_image_domain_state() 把 net_content 視為與
ingredients／active_or_key_ingredients／usage／warnings 同等強度的結構化
證據，導致 OCR 把畫面上的頁碼（例如「4/8」）誤判成內容量字串時，這個弱
訊號會蓋過 image_tool 已經給出的明確 visual_domain_hint（clearly_non_product
／general_non_health_product），讓 IKEA／ADILS leg 這類非保健食品照片被
誤判成 supplement_or_food。
"""

import sys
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


def _collect_flex_button_labels(node) -> list[str]:
    """在整個 Flex JSON 結構中遞迴找出所有 postback/message 按鈕的 label，
    不假設 footer/footer_contents 的確切巢狀 key，避免測試跟版面實作耦合。
    """
    labels: list[str] = []
    if isinstance(node, dict):
        if node.get("type") == "button":
            action = node.get("action") or {}
            label = action.get("label")
            if label:
                labels.append(label)
        for value in node.values():
            labels.extend(_collect_flex_button_labels(value))
    elif isinstance(node, list):
        for item in node:
            labels.extend(_collect_flex_button_labels(item))
    return labels


def _collect_flex_texts(node) -> list[str]:
    texts: list[str] = []
    if isinstance(node, dict):
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            texts.append(node["text"])
        for value in node.values():
            texts.extend(_collect_flex_texts(value))
    elif isinstance(node, list):
        for item in node:
            texts.extend(_collect_flex_texts(item))
    return texts


# ---------------------------------------------------------------------------
# DEFECT 1 — 魚油×紅麴（high, 有真實 reason_mechanism）「查看判斷依據」
# 按鈕消失，走真正的 production 資料路徑：
#
#   knowledge_retrieval_stage.result.assessed_interactions
#   → generate_interaction_report()
#   → _create_interaction_analysis_context()
#   → build_interaction_flex()
#   →（postback）analysis_context.get_analysis_context()
#   → build_interaction_detail_view() → build_interaction_detail_flex()
#
# 刻意不手動建構已經加工好、已經帶 reason_mechanism 的 interaction_warnings
# fixture——那樣會繞過 _format_interaction_items() 這個真正遺失欄位的邊界。
# ---------------------------------------------------------------------------


def _golden_case_pipeline_result(subject: str, object_: str) -> dict:
    return {
        "knowledge_retrieval_stage": {
            "status": "success",
            "result": {
                "query": {"subjects": [subject], "objects": [object_]},
                "assessed_interactions": [
                    {
                        "subject": subject,
                        "object": object_,
                        "severity": "high",
                        "reason_mechanism": "也具有抗凝血效果",
                        "symptoms": "可能增加出血風險",
                    }
                ],
            },
        },
    }


@pytest.mark.parametrize(
    ("subject", "object_"),
    [("魚油", "紅麴"), ("紅麴", "魚油")],
)
def test_defect1_reason_mechanism_survives_production_path_to_detail_button(subject, object_):
    pipeline_result = _golden_case_pipeline_result(subject, object_)

    report = report_agent.generate_interaction_report(pipeline_result)
    assert report["interaction_warnings"], "golden case 必須真的產出一筆 assessed interaction"

    user_id = "defect1-user"
    analysis_id = main._create_interaction_analysis_context(report, user_id)
    assert analysis_id, "有 interaction_warnings 時必須成功建立 analysis context"
    report["analysis_id"] = analysis_id

    primary_flex = templates.build_interaction_flex(report)

    # Primary 卡本身內容維持既有正確行為：結論＋配對＋影響。
    primary_texts = " ".join(_collect_flex_texts(primary_flex))
    assert "不建議直接一起使用" in primary_texts
    assert "可能增加出血風險" in primary_texts

    # 核心驗收：「查看判斷依據」按鈕必須出現（Defect 1 之前這裡會是空的）。
    button_labels = _collect_flex_button_labels(primary_flex)
    assert "查看判斷依據" in button_labels

    # 舊的兩顆按鈕已合併，不應該同時存在分開的「查看詳細原因」／
    # 「查看資料來源」。
    assert "查看詳細原因" not in button_labels
    assert "查看資料來源" not in button_labels

    # 走真正的 postback 讀取路徑：analysis_context 取回 → Detail view → Detail flex。
    context = analysis_context.get_analysis_context(analysis_id, requesting_user_id=user_id)
    assert context is not None

    detail_view = report_agent.build_interaction_detail_view(context)
    assert detail_view["items"], "Detail 必須至少有一筆項目"
    detail_item = detail_view["items"][0]
    assert detail_item["reason_mechanism"] == "也具有抗凝血效果"
    assert detail_item["symptoms"] == "可能增加出血風險"
    assert detail_view["evidence_boundary_note"]
    assert detail_view["sources"]

    detail_flex = templates.build_interaction_detail_flex(detail_view)
    detail_texts = " ".join(_collect_flex_texts(detail_flex))
    assert "也具有抗凝血效果" in detail_texts
    assert "可能增加出血風險" in detail_texts
    # 資料來源措辭必須是使用者友善文字，不能外露內部 token（既有規範，
    # 這裡連帶確認沒有被本次修正破壞）。
    assert "local_health_interaction_csv" not in detail_texts
    assert "系統整理的交互作用資料" in detail_texts


def test_defect1_information_gain_gate_still_hides_button_when_no_real_evidence():
    """反面案例：假設資料集裡這筆交互作用真的沒有 reason_mechanism、也只有
    一筆——Information Gain Gate 必須仍然隱藏按鈕，不能因為這次修正變成
    「每一筆都無條件顯示」。
    """
    pipeline_result = {
        "knowledge_retrieval_stage": {
            "status": "success",
            "result": {
                "query": {"subjects": ["維他命C"], "objects": ["鐵劑"]},
                "assessed_interactions": [
                    {
                        "subject": "維他命C",
                        "object": "鐵劑",
                        "severity": "low",
                        "reason_mechanism": "",
                        "symptoms": "可能影響吸收",
                    }
                ],
            },
        },
    }
    report = report_agent.generate_interaction_report(pipeline_result)
    analysis_id = main._create_interaction_analysis_context(report, "defect1-negative-user")
    report["analysis_id"] = analysis_id

    primary_flex = templates.build_interaction_flex(report)
    button_labels = _collect_flex_button_labels(primary_flex)
    assert "查看判斷依據" not in button_labels


# ---------------------------------------------------------------------------
# DEFECT 2 — IKEA／ADILS leg：net_content="4/8"（OCR 誤把頁碼當內容量）
# 不得蓋過 image_tool 已經明確給出的 visual_domain_hint=clearly_non_product。
# 使用完整、真實形狀的 payload（含 net_content、含 visual_domain_hint、含
# 真實 raw_analysis_text），走真正的 /callback webhook → BackgroundTasks
# 執行路徑，不是只呼叫 _resolve_image_domain_state() 本身。
# ---------------------------------------------------------------------------


def test_defect2_ikea_with_page_counter_net_content_still_excluded_via_webhook(monkeypatch):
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
                    "visual_domain_hint": {
                        "domain": "clearly_non_product",
                        "reason": "畫面是家具型錄頁面，非保健食品或食品標示",
                    },
                },
                "analysis_text": "ikea.com.tw\n4/8\nADILS 椅腳\nadils-leg\n",
            },
            "combined_semantic_result": {
                "label_information": {
                    "brand_name": "IKEA",
                    "product_name": "ADILS leg",
                    "ingredients": [],
                    "active_or_key_ingredients": [],
                    "usage": None,
                    "warnings": [],
                    # Defect 2 的關鍵：OCR 把頁碼「4/8」誤判成內容量。
                    "net_content": "4/8",
                },
                "entities": {"products": ["ADILS leg"], "brands": ["IKEA"]},
                "claims": [],
            },
        },
    )
    monkeypatch.setattr(main, "run_product_retrieval", _fail_if_called("run_product_retrieval"))

    _post_image_event(monkeypatch)

    # 立即回覆一律中性，不得宣稱已收到產品照片／開始分析。
    assert len(reply_sent) == 1 and reply_sent[0][0:2] == ("flex", "已收到圖片")

    # 背景任務跑完後：這張圖必須被判定為非領域並排除，provisional bundle
    # 被安全取消（唯一一張圖），不得留下任何 Pending Bundle。
    assert pmb.get_active_bundle_for_owner("u1") is None

    # 必須是「非領域排除」固定文案，不是收件 Flex／不是「開始分析」按鈕、
    # 不是不確定提示。
    assert push_sent == [("text", main.MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT)]
    for kind, *rest in push_sent:
        if kind == "flex":
            raise AssertionError("非領域圖片不得推播任何 Flex（含 Pending Bundle／開始分析按鈕）")


def test_defect2_resolver_unit_prioritizes_explicit_hint_over_weak_net_content():
    """單元層級補充驗證（不取代上方 webhook-level 測試）：net_content 單獨
    存在時，不得蓋過明確的 clearly_non_product／general_non_health_product
    visual hint；同一組 net_content 在完全沒有 hint 時仍必須維持舊行為
    （不誤擋正常保健食品照片）。
    """
    label_information = {
        "brand_name": "IKEA", "product_name": "ADILS leg",
        "ingredients": [], "active_or_key_ingredients": [], "usage": None,
        "warnings": [], "net_content": "4/8",
    }
    entities = {"products": ["ADILS leg"], "brands": ["IKEA"]}
    raw_text = "ikea.com.tw\n4/8\nADILS 椅腳\n"

    # 有明確 clearly_non_product hint：net_content 不得覆蓋。
    assert main._resolve_image_domain_state(
        label_information, entities, raw_text,
        visual_domain_hint={"domain": "clearly_non_product", "reason": "家具型錄"},
    ) == main.IMAGE_DOMAIN_CLEARLY_NON_PRODUCT

    # 有明確 general_non_health_product hint：net_content 同樣不得覆蓋。
    assert main._resolve_image_domain_state(
        label_information, entities, raw_text,
        visual_domain_hint={"domain": "general_non_health_product", "reason": "一般商品"},
    ) == main.IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT

    # 完全沒有 hint 時，net_content 仍可以是弱訊號（維持舊行為，避免誤擋
    # 「只有內容量欄位」的正常保健食品照片）。
    assert main._resolve_image_domain_state(
        {"net_content": "60 顆"}, {}, "",
        visual_domain_hint=None,
    ) == main.IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD

    # 真正的結構化保健品證據（ingredients／usage／warnings／
    # active_or_key_ingredients）依然優先於任何 hint，不受本次修正影響。
    assert main._resolve_image_domain_state(
        {"active_or_key_ingredients": ["魚油"]}, {}, "",
        visual_domain_hint={"domain": "clearly_non_product", "reason": "誤判"},
    ) == main.IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD
