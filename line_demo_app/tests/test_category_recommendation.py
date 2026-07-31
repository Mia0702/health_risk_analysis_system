"""迴歸測試：CATEGORY_RECOMMENDATION（category_recommendation_query）意圖的報告與卡片內容。

規則（對應使用者需求）：
- 不需要品牌或產品名稱，不可以出現「資訊不足，請補充品牌與產品名稱」這類訊息。
- 只回答相關保健成分類別，不推薦特定品牌。
- 固定提醒購買或食用前詢問醫師、藥師或藥局專業人員。
- 不得宣稱治療疾病。
"""

from line_demo_app.report_agent import generate_category_recommendation_report
from line_demo_app.templates import build_category_recommendation_flex


def _pipeline_result_for_text(text: str) -> dict:
    return {"original_input": {"text": text}, "pipeline": {"input_type": "text"}}


def test_report_does_not_ask_user_to_supply_brand_or_product():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("我想保養眼睛，有什麼保健品可以吃")
    )
    full_text = " ".join(str(value) for value in report.values() if isinstance(value, str))
    assert "資訊不足" not in full_text
    assert "請補充" not in full_text


def test_report_identifies_eye_care_ingredient_categories():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("我想保養眼睛，有什麼保健品可以吃")
    )
    assert any("葉黃素" in item for item in report["ingredient_categories"])


def test_report_does_not_recommend_specific_brand():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("我想保養眼睛，有什麼保健品可以吃")
    )
    assert "brand_name" not in report
    full_text = " ".join(str(value) for value in report.values() if isinstance(value, str))
    # 不應出現任何已知品牌字樣（本系統目前資料庫中的品牌名稱不應該被硬塞進建議內容）。
    assert "大研生醫" not in full_text
    assert "金禾康" not in full_text


def test_report_always_reminds_consulting_professionals():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("想顧肝，有推薦的保健品嗎")
    )
    full_text = " ".join(str(value) for value in report.values() if isinstance(value, str))
    assert "醫師" in full_text
    assert "藥師" in full_text or "藥局" in full_text


def test_report_does_not_claim_to_treat_disease():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("我想保養眼睛，有什麼保健品可以吃")
    )
    full_text = " ".join(str(value) for value in report.values() if isinstance(value, str))
    for banned_word in ("治療", "治癒", "根治", "痊癒"):
        assert banned_word not in full_text


def test_report_falls_back_gracefully_when_topic_not_recognized():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("想保養一下，有什麼保健品可以吃")
    )
    assert report["ingredient_categories"]
    full_text = " ".join(str(value) for value in report.values() if isinstance(value, str))
    assert "資訊不足" not in full_text


def test_build_category_recommendation_flex_returns_bubble():
    report = generate_category_recommendation_report(
        _pipeline_result_for_text("我想保養眼睛，有什麼保健品可以吃")
    )
    flex = build_category_recommendation_flex(report)
    assert isinstance(flex, dict)
    assert flex["type"] == "bubble"
    assert "body" in flex
    assert "header" in flex
