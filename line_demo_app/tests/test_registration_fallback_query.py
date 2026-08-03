"""迴歸測試：registration_query 因語意萃取未產生品牌／品名，把原始問句中的
查詢語氣詞彙移除後，取得 fallback_product_query 供既有查詢流程使用。

失敗案例：「雙鶴極品靈芝有登記合法嗎」，語意萃取的 label_information.brand_name
／product_name 皆為 None（GPT 只把整句話當成一筆宣稱萃取出來，沒有填入
label_information），導致 product_retrieval_stage.status == "skipped"，
Supabase／Neo4j／TFDA 三個來源完全沒有被嘗試查詢。

規則：
1. 保留現有語意萃取結果優先（這裡只測試「移除查詢詞彙」這個純文字函式本身）。
2. intent=registration_query 且 brand_name、product_name 都空時，
   從原始問句移除「有登記、登記合法、是否合法、合法嗎、許可證、核可、嗎」等查詢詞。
3. 將剩餘文字作為 fallback_product_query。
5. 不得自行拆出或捏造品牌（固定整段剩餘文字當作 product_name，不拆分）。
"""

from line_demo_app.report_agent import derive_registration_fallback_product_query


def _pipeline_result(text: str) -> dict:
    return {"original_input": {"text": text}}


def test_strips_registration_query_phrases_from_original_text():
    result = derive_registration_fallback_product_query(
        _pipeline_result("雙鶴極品靈芝有登記合法嗎")
    )
    assert result == "雙鶴極品靈芝"


def test_strips_license_and_approval_keywords():
    # 本輪新增「有許可證嗎」「有核可嗎」整組查詢語氣詞彙（而不是只有「許可證」
    # 「核可」「嗎」個別片段），清理後不再留下「有」這個孤字尾巴。
    assert derive_registration_fallback_product_query(
        _pipeline_result("大研魚油有許可證嗎")
    ) == "大研魚油"
    assert derive_registration_fallback_product_query(
        _pipeline_result("大研魚油有核可嗎")
    ) == "大研魚油"


def test_meaningless_question_after_stripping_returns_empty_string():
    """規則：無意義問句清理後為空時，回傳空字串，呼叫端才允許維持 skipped。"""
    assert derive_registration_fallback_product_query(_pipeline_result("有登記合法嗎")) == ""
    assert derive_registration_fallback_product_query(_pipeline_result("")) == ""


def test_does_not_split_or_fabricate_brand_name():
    """規則 5：不得自行拆出或捏造品牌，剩餘文字整段回傳，不拆分成品牌／品名。"""
    result = derive_registration_fallback_product_query(
        _pipeline_result("雙鶴極品靈芝有登記合法嗎")
    )
    assert isinstance(result, str)
    assert "、" not in result
    assert result == "雙鶴極品靈芝"
