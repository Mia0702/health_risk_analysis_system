"""測試 LINE 個人化安全設定檔 MVP 的個人化交互作用規則（report_agent.py）。

核心原則：current_supplements／medication_or_diet_notes 是使用者過去自願
確認的既有資訊，但「本次查詢的產品」不一定代表使用者已經在用；只有本次
訊息本身就是 confirmed_co_use，或使用者本次明確確認「現在也有吃」本次
查詢的產品時，才可以形成 confirmed interaction。Profile 不得覆蓋
interaction_context_status。

這裡直接使用真實的 LocalCsvAdapter 資料（魚油 x 紅麴為真實存在的交互作用
紀錄），不 mock 查詢結果，只 mock 網路／LLM 無關的部分。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from report_agent import generate_demo_report


def _profile_context(*, available=True, current_supplements=None, allergies=None, last_reviewed="2026-08-01T00:00:00+00:00"):
    return {
        "profile_available": available,
        "profile_source": "line_self_reported",
        "profile_last_reviewed_at": last_reviewed if available else None,
        "current_supplements": current_supplements or [] if available else [],
        "chronic_conditions": [],
        "allergies": allergies or [] if available else [],
        "special_conditions": [],
        "medication_or_diet_notes": [],
    }


def _pipeline_result(
    *,
    raw_text: str,
    subjects: list[str],
    interaction_context_status: str = "product_only",
    profile_context: dict | None = None,
    verified_ingredients: list[str] | None = None,
    product_name: str = "魚油頂級膠囊",
) -> dict:
    product = None
    if verified_ingredients is not None:
        product = {
            "product_name": product_name,
            "brand_name": None,
            "ingredients": verified_ingredients,
        }
    result: dict = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": raw_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": product_name, "brand_name": None},
                    "entities": {},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "found" if product else "not_found",
            "source": "supabase" if product else None,
            "product": product,
            "attempted_sources": ["supabase"],
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {
                "query": {"subjects": subjects, "objects": [], "raw_text": raw_text},
                "interaction_results": [],
                "potential_interactions": [],
                "assessed_interactions": [],
                "confirmed_interactions": [],
                "interaction_context_status": interaction_context_status,
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [],
                "confirmed_user_items": [],
                "negated_user_items": [],
                "requested_pair_items": [],
            },
            "error": None,
        },
    }
    if profile_context is not None:
        result["user_profile_context"] = profile_context
    return result


# ---------------------------------------------------------------------------
# 測項 17／18：非 confirmed co-use 情境下的個人化提醒
# ---------------------------------------------------------------------------


def test_profile_supplement_shows_hypothetical_hint_not_confirmed():
    """測項 17／18：設定檔有紅麴、查詢魚油且本次訊息只是單純提問時，只顯示
    「若使用此魚油」的假設語氣提醒，不得宣稱已經同時使用，也不得形成
    confirmed interaction。
    """
    pipeline_result = _pipeline_result(
        raw_text="魚油有什麼注意事項",
        subjects=["魚油"],
        interaction_context_status="product_only",
        profile_context=_profile_context(current_supplements=["紅麴"]),
    )

    report = generate_demo_report(pipeline_result)

    assert report["profile_personalization_applied"] is True
    assert report["profile_confirmed_items"] == ["紅麴"]
    section = report["profile_alert_section"]
    assert section is not None
    assert section["title"] == "依您的設定提醒"
    joined = "".join(section["items"])
    assert "若您打算使用" in joined or "若使用" in joined
    assert "您正在同時使用" not in joined
    assert "已確認您目前有此交互作用" not in joined
    assert report["confirmed_interactions"] == []
    assert report["interaction_context_status"] == "product_only"


# ---------------------------------------------------------------------------
# 測項 19：使用者明確表示正在同時使用
# ---------------------------------------------------------------------------


def test_explicit_self_use_confirmation_forms_confirmed_interaction():
    """測項 19：使用者本次明確表示「我現在也有吃這款魚油」時，才可以將本次
    查詢產品與設定檔已確認項目形成 confirmed interaction。
    """
    pipeline_result = _pipeline_result(
        raw_text="我現在也有吃這款魚油",
        subjects=["魚油"],
        interaction_context_status="product_only",
        profile_context=_profile_context(current_supplements=["紅麴"]),
    )

    report = generate_demo_report(pipeline_result)

    assert report["confirmed_interactions"], "使用者已明確確認本次產品正在使用，應形成 confirmed interaction"
    assert any(item.get("object") == "紅麴" for item in report["confirmed_interactions"])
    assert report["risk_level"] == "high"
    # interaction_context_status 本身仍依本次訊息判定，不被 profile 覆蓋。
    assert report["interaction_context_status"] == "product_only"


# ---------------------------------------------------------------------------
# 測項 20：設定檔中不存在的項目不得加入
# ---------------------------------------------------------------------------


def test_items_not_in_profile_are_not_added(monkeypatch):
    """測項 20：只有設定檔裡實際存在的項目才可以查詢與顯示，不得憑空多出
    使用者沒有填寫過的項目。
    """
    import report_agent as report_agent_module

    captured = {}

    def _fake_lookup(subjects, profile_items):
        captured["subjects"] = subjects
        captured["profile_items"] = profile_items
        return []

    monkeypatch.setattr(report_agent_module, "_lookup_profile_relevant_interactions", _fake_lookup)

    pipeline_result = _pipeline_result(
        raw_text="魚油有什麼注意事項",
        subjects=["魚油"],
        profile_context=_profile_context(current_supplements=["紅麴"]),
    )

    report = generate_demo_report(pipeline_result)

    assert captured["profile_items"] == ["紅麴"]
    assert "抗凝血劑" not in captured["profile_items"]
    assert report["profile_relevant_interactions"] == []
    assert report["profile_alert_section"] is None


# ---------------------------------------------------------------------------
# 測項 21：過敏提醒只使用已驗證產品成分
# ---------------------------------------------------------------------------


def test_allergy_alert_only_uses_verified_ingredients():
    """測項 21：設定 allergies=["魚類"]，已驗證產品成分包含「魚油」時才顯示
    過敏提醒；沒有已驗證成分（product_retrieval_stage 非 found）時不得顯示。
    """
    pipeline_result_with_verified = _pipeline_result(
        raw_text="這款產品好嗎",
        subjects=["魚油頂級膠囊"],
        profile_context=_profile_context(allergies=["魚類"]),
        verified_ingredients=["魚油", "維生素E"],
    )
    report_with_verified = generate_demo_report(pipeline_result_with_verified)
    joined = "".join((report_with_verified["profile_alert_section"] or {"items": []})["items"])
    assert "魚類" in joined
    assert "魚油" in joined

    pipeline_result_without_verified = _pipeline_result(
        raw_text="這款產品好嗎",
        subjects=["魚油頂級膠囊"],
        profile_context=_profile_context(allergies=["魚類"]),
        verified_ingredients=None,
    )
    report_without_verified = generate_demo_report(pipeline_result_without_verified)
    assert report_without_verified["profile_alert_section"] is None


# ---------------------------------------------------------------------------
# 測項 22：未完成 profile 不得影響風險
# ---------------------------------------------------------------------------


def test_unavailable_profile_does_not_affect_risk():
    """測項 22：profile_available=False（尚未完成設定／未同意）時，不得顯示
    任何個人化提醒，也不得影響風險判定。
    """
    pipeline_result = _pipeline_result(
        raw_text="魚油有什麼注意事項",
        subjects=["魚油"],
        profile_context=_profile_context(available=False),
    )

    report = generate_demo_report(pipeline_result)

    assert report["profile_personalization_applied"] is False
    assert report["profile_alert_section"] is None
    assert report["risk_level"] not in {"high", "medium"}


# ---------------------------------------------------------------------------
# P0 迴歸測試（Task A／F）：Current-message explicit negation 優先於
# stored Profile。真實案例：Profile.current_supplements = ["紅麴"]，本次
# 訊息「我沒有吃紅麴，只吃魚油」明確否定紅麴，即使這句話同時包含
# 「有吃」這個字串巧合會誤觸發既有的自我使用確認規則（_has_self_use_
# confirmation_signal 對整句文字比對，沒有排除掉「沒有吃」裡的「有吃」），
# 也不得因此把 Profile 裡的紅麴併入 confirmed interaction。
# ---------------------------------------------------------------------------


def test_negation_excludes_profile_item_from_confirmed_merge():
    pipeline_result = _pipeline_result(
        raw_text="我沒有吃紅麴，只吃魚油",
        subjects=["魚油"],
        interaction_context_status="product_only",
        profile_context=_profile_context(current_supplements=["紅麴"]),
    )
    # 模擬 interaction_checker.py（P0 修正後）正確判定出的 negated_user_items，
    # 這裡沿用既有測試檔案「直接建構 knowledge_retrieval_stage.result」的慣例。
    pipeline_result["knowledge_retrieval_stage"]["result"]["negated_user_items"] = ["紅麴"]

    report = generate_demo_report(pipeline_result)

    # Profile 本身資料不受影響（仍保留在 profile_confirmed_items），只是本次
    # 分析不採用它組成 confirmed interaction。
    assert report["profile_confirmed_items"] == ["紅麴"]
    assert report["confirmed_interactions"] == []
    assert report["interaction_score_contribution"] == 0
    assert report["risk_level"] not in {"high", "medium"}

    section = report["profile_alert_section"]
    if section is not None:
        joined = "".join(section["items"])
        assert "您已表示目前同時使用" not in joined
        assert "此次也確認使用" not in joined
        assert "紅麴" not in joined


def test_negation_still_excludes_profile_item_even_with_explicit_self_use_wording():
    """更嚴格的對照：即使本次訊息明確用「有吃」等自我使用確認語句（觸發
    _has_self_use_confirmation_signal），只要當次已明確否定該項目，仍不得
    把它併入 confirmed interaction——explicit negation 優先於「本次自我
    使用確認」，兩者都優先於 stored Profile。
    """
    pipeline_result = _pipeline_result(
        raw_text="我沒有吃紅麴，我現在只有吃魚油",
        subjects=["魚油"],
        interaction_context_status="product_only",
        profile_context=_profile_context(current_supplements=["紅麴"]),
    )
    pipeline_result["knowledge_retrieval_stage"]["result"]["negated_user_items"] = ["紅麴"]

    report = generate_demo_report(pipeline_result)

    assert report["confirmed_interactions"] == []
    assert not any(item.get("object") == "紅麴" for item in report["profile_relevant_interactions"])


def test_no_profile_context_at_all_is_safe_default():
    """DB 查詢失敗或降級時，pipeline_result 可能完全沒有 user_profile_context
    欄位；此時不得出錯，一律視為沒有個人化提醒。
    """
    pipeline_result = _pipeline_result(raw_text="魚油有什麼注意事項", subjects=["魚油"], profile_context=None)

    report = generate_demo_report(pipeline_result)

    assert report["profile_personalization_applied"] is False
    assert report["profile_alert_section"] is None


# ---------------------------------------------------------------------------
# 測項 23：刪除 profile 後不再產生個人化提醒
# ---------------------------------------------------------------------------


def test_deleted_profile_produces_no_personalized_alerts():
    """測項 23：刪除後 build_user_profile_context() 會回傳 profile_available=False
    （見 test_profile_context.py），這裡驗證 generate_demo_report() 收到這種
    context 時同樣不顯示個人化提醒。
    """
    from profile_context import build_user_profile_context

    deleted_profile_row = {
        "onboarding_status": "completed",
        "consent_personalization": False,
        "deleted_at": "2026-08-02T00:00:00+00:00",
        "current_supplements": ["紅麴"],
        "chronic_conditions": [],
        "allergies": [],
        "special_conditions": [],
        "medication_or_diet_notes": [],
        "last_reviewed_at": "2026-08-01T00:00:00+00:00",
    }
    context_after_delete = build_user_profile_context(deleted_profile_row)

    pipeline_result = _pipeline_result(
        raw_text="魚油有什麼注意事項", subjects=["魚油"], profile_context=context_after_delete
    )
    report = generate_demo_report(pipeline_result)

    assert report["profile_alert_section"] is None
    assert report["profile_personalization_applied"] is False


# ---------------------------------------------------------------------------
# 測項 24：資料來源標示為使用者自行提供
# ---------------------------------------------------------------------------


def test_personalized_alert_source_note_labeled_as_self_reported():
    pipeline_result = _pipeline_result(
        raw_text="魚油有什麼注意事項",
        subjects=["魚油"],
        profile_context=_profile_context(current_supplements=["紅麴"]),
    )

    report = generate_demo_report(pipeline_result)
    section = report["profile_alert_section"]

    assert section is not None
    assert "個人設定資料：由您自行提供" in section["source_note"]
    assert "TFDA" not in section["source_note"]
    assert "醫師" not in section["source_note"] or "醫師或藥師" in "".join(section["items"])
