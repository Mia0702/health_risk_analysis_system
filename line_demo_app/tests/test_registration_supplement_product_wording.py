"""P0 迴歸測試（Neo4j Product Retrieval Phase 1，Section F）：
Product（健康食品許可資料）與 SupplementProduct（錠狀／膠囊食品查驗登記）
found 時的措辭必須明確區分，不得讓使用者誤以為兩者是同一種登記。

真實案例：
- Golden Case A：「威望身寶寧有健康食品許可嗎？」→ Neo4j Product 找到
- Golden Case B：「愛智靈軟膠囊食品有登記嗎？」→ Neo4j SupplementProduct 找到

規則：
- Product found：不得只顯示「合法」，應表達「查到健康食品許可資料」。
- SupplementProduct found：應表達「查到錠狀／膠囊食品查驗登記資料」，並
  明確區分：錠狀／膠囊食品查驗登記 ≠ 健康食品許可 ≠ 具有核准保健功效。
- 兩邊皆查不到：不得說「違法」「假貨」「不安全」，只能說「目前查無完全
  相符紀錄」（既有規則，這裡確認未 regression）。
"""

from line_demo_app.report_agent import generate_registration_report
from line_demo_app.templates import build_registration_flex


def _pipeline_result(product_retrieval_stage: dict, text: str = "") -> dict:
    return {
        "original_input": {"text": text},
        "pipeline": {"input_type": "text"},
        "product_retrieval_stage": product_retrieval_stage,
    }


_HEALTH_FOOD_PRODUCT = {
    "record_type": "health_food_permit",
    "product_name": "威望身寶寧",
    "matched_product_name": "威望身寶寧",
    "brand_name": None,
    "applicant": "維達股份有限公司",
    "matched_applicant": "維達股份有限公司",
    "manufacturer": "維達股份有限公司",
    "license_no": "衛署健食字第A00001號",
    "health_food_permit_number": "衛署健食字第A00001號",
    "ingredients": ["DHA", "魚油(EPA/DHA)"],
    "effects": ["調節血脂"],
    "claims": [],
    "certificate_status": "核可",
    "source_dataset_id": 6951,
    "source_info_id": 19,
}

_SUPPLEMENT_PRODUCT = {
    "record_type": "tablet_capsule_registration",
    "product_name": "愛智靈軟膠囊食品",
    "matched_product_name": "愛智靈軟膠囊食品",
    "name_zh": "愛智靈軟膠囊食品",
    "name_en": "ATTENTIL CAPSULES",
    "brand_name": None,
    "applicant": "達星貿易股份有限公司",
    "matched_applicant": "達星貿易股份有限公司",
    "manufacturer": "達星貿易股份有限公司",
    "license_no": "1086008390",
    "health_food_permit_number": None,
    "ingredients": ["DHA", "魚油(EPA/DHA)"],
    "effects": [],
    "claims": [],
    "issue_date": "2019-05-28",
    "expiry_date": "2029-05-28",
    "source_dataset_id": 9047,
    "source_info_id": 23,
}


# ---------------------------------------------------------------------------
# Product found：不得只顯示「合法」
# ---------------------------------------------------------------------------


def test_product_found_does_not_only_say_legal():
    # source == "neo4j_product" 且 TFDA 交叉核對通過身分核對（真實 Golden
    # Case A 完整跑過 main.py::_attach_registration_tfda_verification() 之後
    # 得到的實際結果），才會是 official_confirmed；這裡直接組出對應的
    # registration_tfda_verification_stage，驗證這個既有狀態機分支
    # （record_type=="health_food_permit" 本輪完全未修改）的文案。
    pipeline_result = _pipeline_result(
        {
            "status": "found",
            "source": "neo4j_product",
            "product": _HEALTH_FOOD_PRODUCT,
            "attempted_sources": ["neo4j_product"],
        }
    )
    pipeline_result["registration_tfda_verification_stage"] = {
        "status": "found",
        "tfda_product": _HEALTH_FOOD_PRODUCT,
        "tfda_verification_attempted": True,
        "tfda_verification_status": "found",
        "tfda_verification_mode": "official_cache",
    }
    report = generate_registration_report(pipeline_result)

    assert report["conclusion_text"] != "合法"
    assert "合法" not in report["conclusion_text"]
    # 應表達「查到健康食品許可資料」的語意。
    assert "健康食品許可" in report["conclusion_text"]


def test_product_found_matched_name_and_applicant_correct():
    pipeline_result = _pipeline_result(
        {
            "status": "found",
            "source": "neo4j_product",
            "product": _HEALTH_FOOD_PRODUCT,
            "attempted_sources": ["neo4j_product"],
        }
    )
    report = generate_registration_report(pipeline_result)

    assert report["matched_product_name"] == "威望身寶寧"
    assert report["matched_applicant"] == "維達股份有限公司"


# ---------------------------------------------------------------------------
# SupplementProduct found：應表達「查到錠狀／膠囊食品查驗登記資料」，
# 並明確區分三者不相等
# ---------------------------------------------------------------------------


def test_supplement_product_found_uses_distinct_wording():
    pipeline_result = _pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_supplement_product"],
        }
    )
    report = generate_registration_report(pipeline_result)

    assert "錠狀" in report["conclusion_text"] or "膠囊" in report["conclusion_text"]
    assert "健康食品許可" in report["conclusion_text"]
    # 明確區分：不得暗示這是健康食品許可，也不得暗示已核准保健功效。
    assert "不代表已核准保健功效" in report["conclusion_text"]
    assert "合法" not in report["conclusion_text"]

    flex = build_registration_flex(report)
    import json

    flex_text = json.dumps(flex, ensure_ascii=False)
    assert "違法" not in flex_text.replace("這不等於產品違法", "")
    assert "假貨" not in flex_text
    assert "不安全" not in flex_text


def test_supplement_product_verification_not_marked_official_confirmed():
    """SupplementProduct 不是健康食品許可證，不得被標成 official_confirmed
    （那個狀態的既有語意專屬於 TFDA 健康食品官方核對通過）。
    """
    pipeline_result = _pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_supplement_product"],
        }
    )
    report = generate_registration_report(pipeline_result)

    assert report["registration_verification_status"] != "official_confirmed"
    assert report["verification_available"] is False


def test_supplement_and_health_food_conclusions_are_different():
    """同一份 generate_registration_report()，record_type 不同時，
    conclusion_text 不得相同（確認兩者真的有被區分開來）。
    """
    health_food_result = _pipeline_result(
        {
            "status": "found",
            "source": "neo4j_product",
            "product": _HEALTH_FOOD_PRODUCT,
            "attempted_sources": ["neo4j_product"],
        }
    )
    supplement_result = _pipeline_result(
        {
            "status": "found",
            "source": "neo4j_supplement_product",
            "product": _SUPPLEMENT_PRODUCT,
            "attempted_sources": ["neo4j_supplement_product"],
        }
    )

    health_food_report = generate_registration_report(health_food_result)
    supplement_report = generate_registration_report(supplement_result)

    assert health_food_report["conclusion_text"] != supplement_report["conclusion_text"]


# ---------------------------------------------------------------------------
# 兩邊皆查不到：不得說違法／假貨／不安全（既有規則，確認未 regression）
# ---------------------------------------------------------------------------


def test_not_found_still_does_not_claim_illegal_fake_or_unsafe():
    pipeline_result = _pipeline_result(
        {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": [
                "neo4j_product(connected_no_match)",
                "neo4j_supplement_product(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        }
    )
    report = generate_registration_report(pipeline_result)

    sanitized = report["conclusion_text"].replace("這不等於產品違法", "")
    assert "違法" not in sanitized
    assert "假貨" not in report["conclusion_text"]
    assert "不安全" not in report["conclusion_text"]
    assert "目前沒有查到相符的健康食品許可／登記紀錄" in report["conclusion_text"]
