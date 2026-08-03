"""迴歸測試：registration_query 的 registration_verification_status 狀態機。

背景：真實 LINE 畫面過去「雙鶴極品靈芝」只依 Supabase found 就顯示「已查詢到
相符的官方登記資料。」，TFDA 從未被實際查詢過。本次修正要求：只有
(1) TFDA 直接命中，或 (2) Supabase／Neo4j 找到有效健康食品許可證後，再以
許可證字號查詢 TFDA 且身分（品名＋申請商）合理相符，才可以回
official_confirmed。
"""

from line_demo_app.report_agent import generate_registration_report
from line_demo_app.templates import build_registration_flex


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


def _pipeline_result(
    source: str,
    product_name: str,
    applicant: str,
    permit_number: str | None,
    query_text: str = "",
) -> dict:
    return {
        "original_input": {"text": query_text},
        "pipeline": {"input_type": "text"},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": source,
            "product": {
                "product_name": product_name,
                "brand_name": applicant,
                "matched_product_name": product_name,
                "matched_applicant": applicant,
                "health_food_permit_number": permit_number,
                "license_no": permit_number,
            },
            "query": {"brand_name": None, "product_name": product_name},
            "attempted_sources": [source],
        },
    }


# ---------------------------------------------------------------------------
# 規則 12：Supabase 單獨 found 不得回 official_confirmed。
# ---------------------------------------------------------------------------


def test_supabase_alone_found_does_not_return_official_confirmed():
    pipeline_result = _pipeline_result(
        source="supabase",
        product_name="雙鶴極品靈芝",
        applicant="勇健工業股份有限公司",
        permit_number="衛署健食字第A00003號",
    )
    # 故意不附加 registration_tfda_verification_stage，模擬「main.py 尚未／
    # 無法完成 TFDA 交叉核對」的情境。
    report = generate_registration_report(pipeline_result)

    assert report["registration_verification_status"] != "official_confirmed"
    assert report["registration_verification_status"] == "local_record_found"
    assert "官方登記資料" not in report["conclusion_text"]

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "已在 TFDA 公開資料查到相符的健康食品許可紀錄" not in flex_text


# ---------------------------------------------------------------------------
# 規則 13：TFDA 以許可證核對成功後才可回 official_confirmed。
# ---------------------------------------------------------------------------


def test_tfda_cross_check_success_returns_official_confirmed():
    pipeline_result = _pipeline_result(
        source="supabase",
        product_name="雙鶴極品靈芝",
        applicant="勇健工業股份有限公司",
        permit_number="衛署健食字第A00003號",
    )
    pipeline_result["registration_tfda_verification_stage"] = {
        "status": "found",
        "permit_number": "衛署健食字第A00003號",
        "tfda_product": {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
        },
    }
    report = generate_registration_report(pipeline_result)

    assert report["registration_verification_status"] == "official_confirmed"
    assert report["conclusion_text"] == "已在 TFDA 公開資料查到相符的健康食品許可紀錄。"
    assert report["verification_source_label"] == "TFDA 公開資料"


def test_tfda_direct_hit_is_always_official_confirmed_without_cross_check():
    pipeline_result = _pipeline_result(
        source="tfda",
        product_name="雙鶴極品靈芝",
        applicant="勇健工業股份有限公司",
        permit_number="衛署健食字第A00003號",
    )
    # source 已經是 tfda，不需要（也不應該）另外附加交叉核對 stage。
    report = generate_registration_report(pipeline_result)
    assert report["registration_verification_status"] == "official_confirmed"


# ---------------------------------------------------------------------------
# 規則 14／16：TFDA 許可證相同但產品名稱或申請商明顯不符時不得確認；
# 不得只因為名稱都包含「靈芝」就視為同一產品。
# ---------------------------------------------------------------------------


def test_permit_match_with_different_product_and_applicant_is_not_confirmed():
    """「雙鶴極品靈芝」與「如新華茂超級靈芝」都含「靈芝」二字，但品名整體
    相似度低、申請商完全不同（分屬不同公司），不得因為都有「靈芝」就視為
    同一產品，也不得回 official_confirmed。
    """
    pipeline_result = _pipeline_result(
        source="supabase",
        product_name="雙鶴極品靈芝",
        applicant="勇健工業股份有限公司",
        permit_number="衛署健食字第A00003號",
    )
    pipeline_result["registration_tfda_verification_stage"] = {
        "status": "found",
        "permit_number": "衛署健食字第A00003號",
        "tfda_product": {
            "product_name": "如新華茂超級靈芝",
            "matched_product_name": "如新華茂超級靈芝",
            "brand_name": "美商如新華茂股份有限公司台灣分公司",
            "matched_applicant": "美商如新華茂股份有限公司台灣分公司",
            "health_food_permit_number": "衛署健食字第A00023號",
        },
    }
    report = generate_registration_report(pipeline_result)

    assert report["registration_verification_status"] != "official_confirmed"
    assert report["registration_verification_status"] == "confirmation_required"

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "已在 TFDA 公開資料查到相符的健康食品許可紀錄" not in flex_text


# ---------------------------------------------------------------------------
# 規則 15：registration found 卡片必須顯示產品名稱、申請商與許可證。
# ---------------------------------------------------------------------------


def test_found_card_shows_matched_product_name_applicant_and_permit():
    pipeline_result = _pipeline_result(
        source="supabase",
        product_name="雙鶴極品靈芝",
        applicant="勇健工業股份有限公司",
        permit_number="衛署健食字第A00003號",
    )
    pipeline_result["registration_tfda_verification_stage"] = {
        "status": "found",
        "permit_number": "衛署健食字第A00003號",
        "tfda_product": {
            "product_name": "雙鶴極品靈芝",
            "matched_product_name": "雙鶴極品靈芝",
            "brand_name": "勇健工業股份有限公司",
            "matched_applicant": "勇健工業股份有限公司",
            "health_food_permit_number": "衛署健食字第A00003號",
        },
    }
    report = generate_registration_report(pipeline_result)
    assert report["matched_product_name"] == "雙鶴極品靈芝"
    assert report["matched_applicant"] == "勇健工業股份有限公司"
    assert report["health_food_permit_number"] == "衛署健食字第A00003號"

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "雙鶴極品靈芝" in flex_text
    assert "勇健工業股份有限公司" in flex_text
    assert "衛署健食字第A00003號" in flex_text
    assert "驗證來源" in flex_text
