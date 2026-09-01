"""字卡重整（Flex Message 呈現整理）與延伸查詢 postback 測試。

本輪只在既有「intent → report → flex」架構上重新整理使用者看到的畫面，
並新增 Analysis Context Store（見 analysis_context.py）供「查看成分風險」
「查看資料來源」postback 沿用上一次分析結果，不重新設計研究流程／RAG／
Interaction Context／資料庫架構。
"""

import json
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import analysis_context
import main
from report_agent import build_ingredient_risk_view, has_sufficient_ingredient_data
from templates import (
    build_ingredient_risk_flex,
    build_insufficient_info_flex,
    build_registration_flex,
    build_product_query_flex,
    _build_scam_warning_flex,
    CARD_ACCENT_COLORS,
)


@pytest.fixture(autouse=True)
def _clean_analysis_context_store():
    analysis_context._reset_store_for_tests()
    yield
    analysis_context._reset_store_for_tests()


# ---------------------------------------------------------------------------
# 1. 登記查詢只產生一張 Product Verification Flex
# ---------------------------------------------------------------------------


def test_registration_query_produces_single_product_verification_flex(monkeypatch):
    pipeline_result = {
        "product_retrieval_stage": {"status": "not_found", "attempted_sources": []},
        "semantic_extraction_stage": {
            "semantic_result": {"extracted_information": {"label_information": {"product_name": "測試魚油"}}}
        },
        "original_input": {"text": "測試魚油有登記嗎？"},
    }
    kind, alt_text, flex_content = main._build_outgoing_message(pipeline_result, "registration_query", "line_user_1")

    assert kind == "flex"
    # 只有一張 bubble，不是 carousel（不會同時附上其他分析大卡）。
    assert flex_content["type"] == "bubble"
    assert flex_content["header"]["contents"][0]["text"] == "健康食品許可證查詢"


# ---------------------------------------------------------------------------
# 2. Product Verification Flex 有「查看成分風險」postback
# ---------------------------------------------------------------------------


def test_registration_flex_has_ingredient_risk_postback_button_when_analysis_id_present():
    report = {
        "conclusion_emoji": "🟡",
        "conclusion_text": "查無資料。",
        "analysis_id": "abc123",
    }
    flex = build_registration_flex(report)
    buttons = [c for c in flex["footer"]["contents"] if c.get("type") == "button"]
    labels = [b["action"]["label"] for b in buttons]

    assert "查看成分風險" in labels
    assert "查看資料來源" in labels
    risk_button = next(b for b in buttons if b["action"]["label"] == "查看成分風險")
    assert risk_button["action"]["data"] == "action=analyze_ingredient_risk&analysis_id=abc123"


def test_product_query_flex_has_no_postback_buttons_without_analysis_id():
    report = {
        "product_identified": True,
        "product_name": "測試魚油",
        "brand_name": "測試品牌",
        "related_products": [],
        "related_brands": [],
        "note": "",
    }
    flex = build_product_query_flex(report)
    buttons = [c for c in flex["footer"]["contents"] if c.get("type") == "button"]
    assert buttons == []


# ---------------------------------------------------------------------------
# 3. analysis_id 是 opaque token
# ---------------------------------------------------------------------------


def test_analysis_id_is_opaque_and_does_not_leak_sensitive_content():
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="U1234567890abcdef",
        intent="product_query",
        brand_name="大研生醫",
        product_name="德國頂級魚油",
        verified_ingredients=["魚油", "EPA"],
        risk_level="low",
        interaction_warnings=[],
        source_summary=["產品資料庫"],
    )

    assert "德國頂級魚油" not in analysis_id
    assert "大研生醫" not in analysis_id
    assert "魚油" not in analysis_id
    assert "U1234567890abcdef" not in analysis_id
    # UUID4 hex：32 個十六進位字元。
    assert len(analysis_id) == 32
    int(analysis_id, 16)  # 必須是合法的十六進位字串，不會拋例外


# ---------------------------------------------------------------------------
# 4. 點擊成分風險：沿用前一次 analysis context，不重新要求產品名稱，
#    不重新送出產品查證卡，只回新的 Ingredient Risk Flex。
# ---------------------------------------------------------------------------


def test_click_ingredient_risk_reuses_context_and_returns_only_ingredient_risk_flex(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_1",
        intent="product_query",
        brand_name="測試品牌",
        product_name="測試魚油",
        verified_ingredients=["魚油", "維生素E"],
        risk_level="medium",
        interaction_warnings=[
            {"subject": "魚油", "object": "抗凝血藥", "severity": "medium", "reason_mechanism": "可能影響凝血功能"}
        ],
        source_summary=["產品資料庫", "知識圖譜"],
    )

    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))

    main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_1", "reply-token-1")

    assert len(sent) == 1
    kind, alt_text, flex_content = sent[0]
    assert kind == "flex"
    assert flex_content["header"]["contents"][0]["text"] == "成分風險摘要"
    # 不得重新送出原本的 Product Verification Flex。
    assert flex_content["header"]["contents"][0]["text"] not in {"健康食品許可證查詢", "產品查詢"}


# ---------------------------------------------------------------------------
# 5. context 沒有完整成分 → Insufficient Flex
# ---------------------------------------------------------------------------


def test_click_ingredient_risk_without_verified_ingredients_shows_insufficient_flex(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_1",
        intent="registration_query",
        brand_name=None,
        product_name="測試魚油",
        verified_ingredients=[],
        risk_level=None,
        interaction_warnings=[],
        source_summary=["產品資料庫"],
    )

    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))

    main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_1", "reply-token-1")

    assert len(sent) == 1
    kind, alt_text, flex_content = sent[0]
    assert kind == "flex"
    # Release Acceptance Fix RA-1 Section 8：措辭改成「我不能可靠列出或
    # 推測成分」，不是要求使用者自己知道答案的「需要您補充」。
    assert flex_content["header"]["contents"][0]["text"] == "目前沒有可用的成分資料"


def test_has_sufficient_ingredient_data_helper():
    assert has_sufficient_ingredient_data({"verified_ingredients": ["魚油"]}) is True
    assert has_sufficient_ingredient_data({"verified_ingredients": []}) is False
    assert has_sufficient_ingredient_data({}) is False


# ---------------------------------------------------------------------------
# 6. expired analysis_id → 要求重新查詢
# ---------------------------------------------------------------------------


def test_expired_analysis_id_prompts_requery(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(owner_user_id="line_user_1", verified_ingredients=["魚油"])
    # 直接竄改過期時間，模擬已過期（不 sleep 15 分鐘）。
    analysis_context._STORE[analysis_id]["expires_at"] = 0

    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))

    main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_1", "reply-token-1")

    assert sent == [("text", main.ANALYSIS_EXPIRED_MESSAGE)]


def test_unknown_analysis_id_prompts_requery(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))

    main._handle_analysis_extension_postback("analyze_ingredient_risk", "does-not-exist", "line_user_1", "reply-token-1")

    assert sent == [("text", main.ANALYSIS_EXPIRED_MESSAGE)]


# ---------------------------------------------------------------------------
# 7. 不同 LINE user 使用另一人的 analysis_id → 不允許取得 context
# ---------------------------------------------------------------------------


def test_different_line_user_cannot_access_others_analysis_context(monkeypatch):
    analysis_id = analysis_context.create_analysis_context(
        owner_user_id="line_user_owner", verified_ingredients=["魚油"]
    )

    sent = []
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))

    main._handle_analysis_extension_postback("analyze_ingredient_risk", analysis_id, "line_user_attacker", "reply-token-1")

    assert sent == [("text", main.ANALYSIS_EXPIRED_MESSAGE)]

    # 反向確認：原 owner 本人可以正常取得。
    assert analysis_context.get_analysis_context(analysis_id, "line_user_owner") is not None


def test_get_analysis_context_pure_function():
    analysis_id = analysis_context.create_analysis_context(owner_user_id="owner", verified_ingredients=["魚油"])
    assert analysis_context.get_analysis_context(analysis_id, "owner") is not None
    assert analysis_context.get_analysis_context(analysis_id, "someone_else") is None
    assert analysis_context.get_analysis_context("nonexistent", "owner") is None
    assert analysis_context.get_analysis_context(None, "owner") is None


# ---------------------------------------------------------------------------
# 8. Ingredient Risk Flex 只顯示 low／medium／high 對應文字
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("severity,label", [("low", "一般注意"), ("medium", "建議留意"), ("high", "需特別留意")])
def test_ingredient_risk_flex_shows_only_bucket_label(severity, label):
    """Round B.2 Task 14／15：ingredient_risk_status 只依 interaction_warnings
    各自的 severity 決定，不再讀取 context["risk_level"]（那是 claim-analysis
    的風險等級，跟成分本身有沒有已知交互作用是不同的問題）。"""
    risk_view = build_ingredient_risk_view(
        {
            "product_name": "測試魚油",
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [
                {"subject": "魚油", "object": "紅麴", "severity": severity, "reason_mechanism": "可能產生交互作用"}
            ],
            "source_summary": ["產品資料庫"],
        }
    )
    assert risk_view["risk_level"] == severity
    assert risk_view["risk_label"] == label

    flex = build_ingredient_risk_flex(risk_view)
    flex_text = json.dumps(flex, ensure_ascii=False)
    assert label in flex_text


def test_unknown_risk_level_uses_insufficient_state_not_low():
    """Round B.1 Task 17：raw_risk_level 不是 low／medium／high（例如完全
    沒有 claims、也沒有交互作用時的 "unknown"）時，不得直接顯示「低風險」
    ——那等於把「沒有證據」講成「證據顯示安全」。改用新的 display-only
    "insufficient" 中性狀態，不覆寫 context 本身的 risk_level（backend
    計分完全不變，這裡只是 user-facing presentation mapping）。"""
    risk_view = build_ingredient_risk_view({"risk_level": "unknown", "verified_ingredients": ["魚油"]})
    assert risk_view["risk_level"] == "insufficient"
    assert risk_view["risk_label"] == "資料有限"


# ---------------------------------------------------------------------------
# 9. 使用者 Flex 不出現內部除錯欄位
# ---------------------------------------------------------------------------


_FORBIDDEN_DEBUG_SUBSTRINGS = [
    "keyword hit",
    "rule score",
    "Agent",
    "RAG",
    "classifier score",
    "connected_no_match",
    "supabase(",
    "neo4j(",
    "tfda(",
]


def test_ingredient_risk_flex_has_no_internal_debug_fields():
    risk_view = build_ingredient_risk_view(
        {
            "risk_level": "high",
            "product_name": "測試魚油",
            "verified_ingredients": ["魚油"],
            "interaction_warnings": [
                {"subject": "魚油", "object": "抗凝血藥", "severity": "high", "reason_mechanism": "可能增加出血風險"}
            ],
            "source_summary": ["產品資料庫", "知識圖譜"],
        }
    )
    flex_text = json.dumps(build_ingredient_risk_flex(risk_view), ensure_ascii=False)
    for forbidden in _FORBIDDEN_DEBUG_SUBSTRINGS:
        assert forbidden not in flex_text


def test_registration_flex_source_summary_hides_internal_status_strings():
    pipeline_result = {
        "product_retrieval_stage": {
            "status": "not_found",
            "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda(connected_no_match)"],
        }
    }
    summary = main._build_verification_source_summary(pipeline_result)
    joined = "、".join(summary)
    assert "connected_no_match" not in joined
    assert "supabase(" not in joined


# ---------------------------------------------------------------------------
# 10／11. High risk Flex 不使用大面積鮮紅背景；單張卡不同時顯示紅黃綠
# ---------------------------------------------------------------------------


def test_high_risk_accent_color_is_soft_not_bright_red():
    assert CARD_ACCENT_COLORS["high"] == "#C9786F"
    assert CARD_ACCENT_COLORS["high"] != "#D93025"
    assert CARD_ACCENT_COLORS["high"] != "#FF0000"


def test_scam_warning_flex_header_uses_soft_color_for_high_risk():
    report = {
        "risk_level": "high",
        "scam_risk_badge": "🟠 高度可疑，建議先查證",
        "scam_suspicious_claims": [],
        "scam_sales_tactics": [],
        "scam_verification_result": {"product_name": "測試", "message": "查無資料不代表已確認為詐騙。", "source_details": []},
        "scam_advice": [],
    }
    flex = _build_scam_warning_flex(report)
    assert flex["header"]["backgroundColor"] == "#C9786F"


def test_scam_warning_flex_does_not_mix_red_yellow_green():
    report = {
        "risk_level": "high",
        "scam_risk_badge": "🟠 高度可疑，建議先查證",
        "scam_suspicious_claims": [{"text": "三天降血壓", "note": "快速療效宣稱"}],
        "scam_sales_tactics": [{"text": "買一送一", "note": "促銷話術"}],
        "scam_verification_result": {"product_name": "測試", "message": "查無資料不代表已確認為詐騙。", "source_details": []},
        "scam_advice": ["優先參考官方資料"],
    }
    flex = _build_scam_warning_flex(report)
    flex_text = json.dumps(flex, ensure_ascii=False)
    # 舊的鮮紅／橙／綠三色不得同時出現在同一張卡（原本可疑宣稱用紅、
    # 可疑話術用橙、建議用綠，這裡改成只有 header／風險判斷用單一主色，
    # 其餘一律中性灰階）。
    assert "#D93025" not in flex_text
    assert "#F29900" not in flex_text
    assert "#188038" not in flex_text


# ---------------------------------------------------------------------------
# 12. not_found 不宣稱違法／假貨／不安全
# ---------------------------------------------------------------------------


def test_registration_not_found_flex_does_not_claim_illegal_or_unsafe():
    report = {
        "conclusion_emoji": "🟡",
        "conclusion_text": "目前未查到此產品的健康食品許可證。這不等於產品違法，它也可能屬於一般食品。",
        "query_scope_note": "本結果僅確認健康食品許可證紀錄，不等同判定一般食品是否合法。",
        "next_step_note": "建議至衛生福利部食品藥物管理署官網自行查詢。",
        "source_detail_note": "Supabase、Neo4j、TFDA 均查無相符紀錄。",
        "verification_available": False,
    }
    flex_text = json.dumps(build_registration_flex(report), ensure_ascii=False)
    # 「這不等於產品違法」是規格要求的既有必要措辭（否定句，明確排除違法
    # 推論），把這句安全用語拿掉之後，才檢查有沒有殘留任何獨立宣稱「違法」
    # 「假貨」「不安全」的句子。
    safe_negations = ["這不等於產品違法", "不一定代表產品違法"]
    sanitized_text = flex_text
    for safe in safe_negations:
        sanitized_text = sanitized_text.replace(safe, "")
    for forbidden in ["違法", "假貨", "未合法登記", "不安全"]:
        assert forbidden not in sanitized_text


# ---------------------------------------------------------------------------
# 13. insufficient 不產生 low risk 結論
# ---------------------------------------------------------------------------


def test_insufficient_flex_does_not_claim_low_risk():
    flex_text = json.dumps(
        build_insufficient_info_flex(
            {
                "headline": "成分風險分析目前無法完成",
                "missing_reason": "目前缺少完整的成分資料。",
                "how_to_fix": "請提供更清楚的成分表照片。",
            }
        ),
        ensure_ascii=False,
    )
    assert "低風險" not in flex_text
    assert "中度注意" not in flex_text
    assert "高風險" not in flex_text


# ---------------------------------------------------------------------------
# 19. user_safety_profiles 不被拿來儲存 analysis context
# ---------------------------------------------------------------------------


def test_analysis_context_store_is_independent_of_user_safety_profiles():
    """analysis_context.py 只能是純記憶體暫存，不得實際讀寫
    user_safety_profiles（個人化安全設定表）或呼叫 Supabase／任何資料庫
    client。模組說明文件裡提到 "user_safety_profiles" 這個字串本身沒關係
    （用來說明兩者刻意分開），這裡要驗證的是「沒有實際程式碼在使用它」。
    """
    import inspect

    source = inspect.getsource(analysis_context)
    assert "import user_profile_repository" not in source
    assert "profile_repo" not in source
    assert "create_client" not in source
    assert ".table(" not in source


def test_create_analysis_context_never_touches_supabase_client(monkeypatch):
    """更直接的行為驗證：即使 user_profile_repository 的 Supabase client
    被下毒（強制丟例外），create_analysis_context／get_analysis_context
    仍必須正常運作，證明兩者執行路徑完全獨立、沒有互相呼叫。
    """
    import user_profile_repository as profile_repo

    def _boom(*args, **kwargs):
        raise AssertionError("analysis_context 不應呼叫 Supabase client")

    monkeypatch.setattr(profile_repo, "_get_client", _boom)

    analysis_id = analysis_context.create_analysis_context(owner_user_id="u1", verified_ingredients=["魚油"])
    context = analysis_context.get_analysis_context(analysis_id, "u1")
    assert context is not None
