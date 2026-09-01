"""Final Release Stabilization — System-Wide Audit + Regulatory Truth +
Evidence Resolution。

不再做 product-by-product patch：每一項修正都對應一個通用的資料契約／
routing／evidence／presentation 問題，見完成報告 Section 40 的 root-cause
對照。本檔案涵蓋 ticket Section 36-38 的驗收案例：

- Section 36：歷史健康食品許可紀錄不得呈現成「✅ 查到健康食品許可」。
- Section 37：每份量／攝取上限不得被誤答成建議每日攝取量。
- Section 38：DHA/EPA 不得無證據直接等同魚油；有明確魚油證據時仍可查詢
  既有魚油×紅麴紀錄。

不修改 Neo4j schema／資料、Supabase、tfda_registry_sync.py、
tfda_merge_v3/、interaction_checker.py 既有交互作用資料、README.md；不
hardcode 維力康／三得利／三多／Simply 等名稱做 production 特殊分支（僅
供 fixture 使用）。
"""

import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import multimodal_merge
import report_agent
import main


# ---------------------------------------------------------------------------
# Section 36：Regulatory Evidence State — Historical Record。
# ---------------------------------------------------------------------------


def _pipeline_result_with_product(product: dict) -> dict:
    return {
        "pipeline": {"input_type": "text"},
        "tool_stage": {"tool_name": "text_tool", "tool_result": {}, "analysis_text": "測試膠囊"},
        "combined_semantic_result": {
            "label_information": {"product_name": "測試膠囊", "brand_name": None},
            "entities": {"products": ["測試膠囊"], "brands": []},
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "found", "source": "neo4j_universal", "product": product,
            "candidates": [product], "attempted_sources": [],
        },
    }


def test_historical_record_not_shown_as_current_permit():
    product = {
        "record_type": "health_food_permit",
        "product_name": "測試膠囊", "matched_product_name": "測試膠囊",
        "applicant": "某公司", "license_no": "衛署健食字第A00036號",
        "status": "失效", "status_suffix_raw": "(本證失效)",
        "status_conflict_flag": False,
    }
    report = report_agent.generate_product_query_report(_pipeline_result_with_product(product))
    assert report["regulatory_evidence_state"] == report_agent.REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD
    assert "查到歷史健康食品許可資料" in report["conclusion_text"]
    assert report["conclusion_text"] != "✅ 查到健康食品許可。"
    assert "查到健康食品許可。" not in report["conclusion_text"]


def test_status_conflict_still_shows_both_official_fields_not_historical():
    """status_conflict_flag=True（欄位互相矛盾）跟「單純歷史」是兩種不同
    狀態，優先權高於歷史判斷，措辭仍是既有 R1 的並列呈現，不能被本輪新增
    的歷史判斷覆蓋掉。"""
    product = {
        "record_type": "health_food_permit",
        "product_name": "測試膠囊", "matched_product_name": "測試膠囊",
        "applicant": "某公司", "license_no": "衛署健食字第A00036號",
        "status": "核可", "status_suffix_raw": "(本證失效)",
        "status_conflict_flag": True,
    }
    report = report_agent.generate_product_query_report(_pipeline_result_with_product(product))
    assert report["regulatory_evidence_state"] == report_agent.REGULATORY_STATE_STATUS_CONFLICT
    assert "官方狀態欄位存在不一致" in report["conclusion_text"]


def test_current_valid_permit_still_shows_success():
    product = {
        "record_type": "health_food_permit",
        "product_name": "威望身寶寧", "matched_product_name": "威望身寶寧",
        "applicant": "維達股份有限公司", "license_no": "衛署健食字第A00001號",
        "status": "核可", "status_suffix_raw": None, "status_conflict_flag": False,
    }
    report = report_agent.generate_product_query_report(_pipeline_result_with_product(product))
    assert report["regulatory_evidence_state"] == report_agent.REGULATORY_STATE_CURRENT_OFFICIAL_RECORD
    assert "查到健康食品許可。" in report["conclusion_text"]


def test_supplement_registration_state_unaffected_by_historical_logic():
    product = {
        "record_type": "tablet_capsule_registration",
        "name_zh": "測試膠囊", "matched_product_name": "測試膠囊",
        "applicant": "某公司", "license_no": "1050000000",
        "status_conflict_flag": False,
    }
    report = report_agent.generate_product_query_report(_pipeline_result_with_product(product))
    assert report["regulatory_evidence_state"] == report_agent.REGULATORY_STATE_OFFICIAL_REGISTRATION_RECORD


def test_historical_record_key_points_labeled_as_historical():
    product = {
        "record_type": "health_food_permit",
        "product_name": "測試膠囊", "matched_product_name": "測試膠囊",
        "applicant": "某公司", "license_no": "衛署健食字第A00036號",
        "status": "失效", "status_suffix_raw": "(本證失效)",
        "status_conflict_flag": False,
    }
    report = report_agent.generate_product_query_report(_pipeline_result_with_product(product))
    joined = "".join(report["key_points"])
    assert "【歷史許可資料】" in joined


def test_historical_source_link_wording_redirects_to_tfda_query():
    product = {
        "record_type": "health_food_permit",
        "status_suffix_raw": "(本證失效)", "status_conflict_flag": False,
        "source_dataset_id": 6951,
        "official_product_url": "https://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?id=99",
    }
    lines = report_agent.build_official_provenance_lines(product)
    joined = "\n".join(lines)
    assert "前往 TFDA 官方查詢" in joined
    assert "歷史資料不代表現行許可" in joined
    assert "查看官方產品頁" not in joined


def test_no_hardcoded_test_product_names_in_regulatory_state_logic():
    source = (BASE_DIR / "report_agent.py").read_text(encoding="utf-8")
    match = re.search(r"def resolve_regulatory_evidence_state.*?return REGULATORY_STATE_UNKNOWN\n", source, re.DOTALL)
    assert match is not None
    body = match.group(0)
    for forbidden in ["維力康", "三多", "三得利", "Simply"]:
        assert forbidden not in body


# ---------------------------------------------------------------------------
# Section 37：Structured Usage Evidence Model — Serving Size vs Maximum
# Limit vs Recommended Dosage。
# ---------------------------------------------------------------------------


def _merge_usage(text: str) -> dict:
    return multimodal_merge._merge_usage_evidence([{"source_index": 0, "text": text}])


def test_serving_size_and_maximum_limit_without_recommendation_not_a_conflict():
    result = _merge_usage("每一份量4顆，一日請勿超過4顆")
    assert result["usage_conflict"] is False
    assert result["serving_size_text"] is not None
    assert result["maximum_limit_text"] is not None
    assert result["has_recommended_dosage"] is False


def test_recommended_dosage_and_maximum_limit_together_not_a_conflict():
    result = _merge_usage("每日建議2顆，一日請勿超過4顆")
    assert result["usage_conflict"] is False
    assert result["has_recommended_dosage"] is True
    assert result["maximum_limit_text"] is not None


def test_missing_usage_plus_evidence_is_not_a_conflict():
    result = multimodal_merge._merge_usage_evidence(
        [{"source_index": 0, "text": ""}, {"source_index": 1, "text": "每日2顆"}]
    )
    assert result["usage_conflict"] is False
    assert result["usage"] == "每日2顆"


def test_two_genuinely_different_recommended_dosages_still_conflict():
    result = multimodal_merge._merge_usage_evidence(
        [{"source_index": 0, "text": "每日建議2顆"}, {"source_index": 1, "text": "每日建議4顆"}]
    )
    assert result["usage_conflict"] is True


def test_foreign_product_serving_size_answer_does_not_claim_recommended_daily_amount():
    replies = []
    orig_reply_text = main.reply_text
    main.reply_text = lambda token, text: replies.append(text)
    try:
        main._handle_follow_up_usage(
            "token",
            {
                "label_usage": "每一份量4顆，一日請勿超過4顆",
                "usage_serving_size_text": "每一份量4顆",
                "usage_maximum_limit_text": "一日請勿超過4顆",
                "usage_has_recommended_dosage": False,
            },
        )
    finally:
        main.reply_text = orig_reply_text
    assert len(replies) == 1
    assert "建議每日吃多少" in replies[0] or "沒有" in replies[0]
    assert "建議每日吃4顆" not in replies[0]
    assert "建議一天4顆" not in replies[0]


# ---------------------------------------------------------------------------
# Section 38：Interaction Anchor Resolution — DHA/EPA vs Fish Oil Evidence。
# ---------------------------------------------------------------------------


def test_dha_epa_only_no_fish_oil_wording_no_auto_mapping():
    subjects = main._derive_interaction_query_subjects(["DHA", "EPA"], [])
    assert "魚油" not in subjects
    assert main._is_dha_epa_only_without_fish_oil_evidence(["DHA", "EPA"], []) is True


def test_explicit_fish_oil_evidence_adds_retrieval_only_alias():
    subjects = main._derive_interaction_query_subjects(["DHA", "EPA"], ["Refined Fish Oil", "DHA", "EPA"])
    assert "魚油" in subjects
    assert main._is_dha_epa_only_without_fish_oil_evidence(["DHA", "EPA"], ["Refined Fish Oil"]) is False


def test_user_explicit_statement_can_supply_fish_oil_evidence():
    """Section 22：使用者自己在追問裡明確說「這是魚油」時，可以當
    user-provided interaction subject，但不得反寫進 display 用的
    product_ingredients。"""
    product_ingredients = ["DHA", "EPA"]
    subjects = main._derive_interaction_query_subjects(
        product_ingredients, [], user_text="這瓶魚油可以跟紅麴一起吃嗎"
    )
    assert "魚油" in subjects
    assert product_ingredients == ["DHA", "EPA"]  # display 欄位不受污染


def test_known_fish_oil_red_yeast_pair_still_queryable_via_alias():
    from intent_classifier import classify_intent

    assert classify_intent("魚油跟紅麴可以一起吃嗎") == "interaction_query"


# ---------------------------------------------------------------------------
# Section 12-13：Label Claim Scoping — sanitize_package_claims_for_risk()。
# ---------------------------------------------------------------------------


def test_usage_text_not_treated_as_advertising_claim():
    claims = [{"claim_text": "每日2顆"}]
    label_info = {"usage": "每日2顆", "warnings": []}
    assert report_agent.sanitize_package_claims_for_risk(claims, label_info) == []


def test_medical_safety_warning_not_treated_as_claim():
    claims = [{"claim_text": "服藥者請詢問醫師"}]
    assert report_agent.sanitize_package_claims_for_risk(claims, {}) == []


def test_storage_instruction_not_treated_as_claim():
    claims = [{"claim_text": "置於陰涼處"}]
    assert report_agent.sanitize_package_claims_for_risk(claims, {}) == []


def test_insurance_disclosure_not_treated_as_claim():
    claims = [{"claim_text": "已投保產品責任險"}]
    assert report_agent.sanitize_package_claims_for_risk(claims, {}) == []


def test_real_marketing_claim_still_flows_through():
    claims = [{"claim_text": "促進代謝"}]
    assert len(report_agent.sanitize_package_claims_for_risk(claims, {})) == 1


def test_high_risk_marketing_claim_still_flows_through():
    claims = [{"claim_text": "治療失眠"}]
    assert len(report_agent.sanitize_package_claims_for_risk(claims, {})) == 1


# ---------------------------------------------------------------------------
# Section 4-6：Non-actionable Conversation Guard（generalized patterns）。
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text,expected_kind", [
    ("哈囉", "greeting"),
    ("你在幹嘛", "capability"),
    ("你在做什麼", "capability"),
    ("你是誰", "capability"),
    ("謝謝", "thanks"),
    ("好的", "acknowledgement"),
    ("嗯", "acknowledgement"),
    ("了解", "acknowledgement"),
    ("傳錯了", "cancel_accidental"),
    ("算了", "cancel_accidental"),
    ("再見", "farewell"),
    ("怎麼用", "help"),
])
def test_non_actionable_conversation_classified_generically(text, expected_kind):
    assert main._classify_non_actionable_conversation(text) == expected_kind


@pytest.mark.parametrize("text", [
    "威望身寶寧",
    "魚油有什麼作用",
    "可以跟紅麴一起吃嗎",
    "大研生醫魚油平常吃魚還需要額外補充嗎",
])
def test_real_questions_not_intercepted_by_conversation_guard(text):
    assert main._classify_non_actionable_conversation(text) is None


def test_conversation_guard_generalizes_beyond_exact_hardcoded_list():
    """Section 5：不得只 exact 一句一句 hardcode——用「你＋在幹嘛」這個
    pattern 錨點驗證同類新句子（例如「你在忙什麼」）也能被泛化涵蓋，不需要
    額外加進 whitelist。"""
    assert main._classify_non_actionable_conversation("你在忙什麼") == "capability"


# ---------------------------------------------------------------------------
# Section 43：No Hardcoded Test Product Special-Casing（本輪新增名稱）。
# ---------------------------------------------------------------------------

_FINAL_ROUND_ACCEPTANCE_NAMES = ["維力康", "三多", "三得利", "Simply"]
_FINAL_ROUND_PRODUCTION_FILES = ["main.py", "report_agent.py", "templates.py", "multimodal_merge.py"]


def test_no_hardcoded_final_round_acceptance_products():
    pattern = re.compile(
        r'(if|elif)\s+.*(?:==|in)\s*[\'"](?:' + "|".join(_FINAL_ROUND_ACCEPTANCE_NAMES) + r')'
    )
    for filename in _FINAL_ROUND_PRODUCTION_FILES:
        path = BASE_DIR / filename
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if line.strip().startswith("#"):
                continue
            match = pattern.search(line)
            assert not match, f"{filename}:{line_no} 疑似硬編碼特殊分支：{line.strip()}"
