"""迴歸測試：registration_query（健康食品許可證查詢）report／Flex 精簡版。

只精簡呈現內容，不改變 Supabase → Neo4j → TFDA 的查詢流程本身
（product_retrieval_stage 由既有流程產生，這裡只讀取）。

規則：
1. 卡片標題為「健康食品許可證查詢」。
2. 查無資料時只顯示四區：查詢結果、查詢範圍、建議下一步、資料來源。
3. conclusion_text 在整張 Flex 只能出現一次。
4. 查詢範圍固定顯示：「本結果僅確認健康食品許可證紀錄，不等同判定一般食品是否合法。」
5. 使用者未輸入字號時，隱藏字號區塊。
6. 製造商與地址皆無資料時，隱藏整個製造商區塊。
7. conclusion_text 不可以再複製到其他說明欄位。
8. 保留各來源實際查詢狀態及 TFDA 系統快取日期。
9. 不修改其他意圖或 Flex。
"""

from line_demo_app.report_agent import generate_registration_report
from line_demo_app.templates import build_registration_flex

QUERY_SCOPE_NOTE = "本結果僅確認健康食品許可證紀錄，不等同判定一般食品是否合法。"

BANNED_PHRASES = [
    "目前系統尚未串接衛福部官方資料庫",
    "尚未串接官方資料庫",
    "無法查詢 TFDA",
    "尚未串接 TFDA",
    "尚未串接TFDA",
    "即時官網查證",
    "即時查詢官網",
    "未偵測到明確字號文字",
]

# 「違法」「不合法」「非法」不能再列為全面禁用的裸字串：查無健康食品許可證的
# 新版必要文字（見 test_registration_not_found_conclusion.py）明確要求誠實
# 提醒使用者「這不等於產品違法」，這是安全、正確的用法；真正要防止的是
# 直接斷言「產品不合法／產品違法」這種違反規則 9 的錯誤判定，改用下面這個
# 更精準的檢查函式取代粗暴的substring 全面禁用。
DIRECT_ILLEGALITY_ASSERTIONS = ["產品不合法", "已違法", "這項產品違法", "屬於違法產品"]


def _assert_does_not_assert_illegality(value) -> None:
    full_text = "\n".join(_all_strings(value))
    for phrase in DIRECT_ILLEGALITY_ASSERTIONS:
        assert phrase not in full_text, f"不可以直接斷言產品違法：{phrase!r}"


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


def _section_titles(flex: dict) -> list[str]:
    """收集 body 內所有「區塊標題」文字（box 的第一個 text 子節點），
    方便確認四區結構；不含 header（header_title 本身也是 bold 文字，
    但不算是內文區塊）。
    """
    titles = []

    def _walk(node):
        if isinstance(node, dict):
            if node.get("type") == "box" and isinstance(node.get("contents"), list) and node["contents"]:
                first = node["contents"][0]
                if isinstance(first, dict) and first.get("type") == "text" and first.get("weight") == "bold":
                    titles.append(first.get("text"))
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(flex.get("body", {}))
    return titles


def _assert_no_banned_phrases(value) -> None:
    full_text = "\n".join(_all_strings(value))
    for phrase in BANNED_PHRASES:
        assert phrase not in full_text, f"仍出現舊文字／不當文字：{phrase!r}"


def _pipeline_result(product_retrieval_stage: dict, text: str = "", label_information: dict | None = None) -> dict:
    result = {
        "original_input": {"text": text},
        "pipeline": {"input_type": "text"},
        "product_retrieval_stage": product_retrieval_stage,
    }
    if label_information is not None:
        result["combined_semantic_result"] = {"label_information": label_information}
    return result


def test_title_is_health_food_license_query():
    report = generate_registration_report(
        _pipeline_result({"status": "skipped", "source": None, "product": None, "attempted_sources": []})
    )
    assert report["title"] == "健康食品許可證查詢"

    flex = build_registration_flex(report)
    assert flex["header"]["contents"][0]["text"] == "健康食品許可證查詢"


def test_not_found_shows_exactly_four_sections_and_scope_note():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "not_found",
                "source": None,
                "product": None,
                "attempted_sources": [
                    "supabase(connected_no_match)",
                    "neo4j(connected_no_match)",
                    "tfda(connected_no_match)",
                ],
            }
        )
    )
    flex = build_registration_flex(report)
    titles = _section_titles(flex)

    assert titles == ["查詢結果", "查詢範圍", "建議下一步", "資料來源"]
    assert QUERY_SCOPE_NOTE in _flex_text(flex)
    _assert_no_banned_phrases(flex)


def test_conclusion_text_appears_exactly_once_in_flex():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "not_found",
                "source": None,
                "product": None,
                "attempted_sources": [
                    "supabase(connected_no_match)",
                    "neo4j(connected_no_match)",
                    "tfda(connected_no_match)",
                ],
            }
        )
    )
    flex = build_registration_flex(report)
    conclusion_text = report["conclusion_text"]

    occurrences = sum(1 for text in _all_strings(flex) if conclusion_text in text)
    assert occurrences == 1

    # 規則 7：conclusion_text 不可以再被複製進其他說明欄位。
    for key in ("result_detail", "query_scope_note", "next_step_note", "source_detail_note"):
        value = report.get(key)
        assert value != conclusion_text
        if value:
            assert conclusion_text not in value


def test_no_license_text_hides_license_section():
    report = generate_registration_report(
        _pipeline_result(
            {"status": "not_found", "source": None, "product": None, "attempted_sources": ["supabase(connected_no_match)"]},
            text="請問這個產品有登記嗎",
        )
    )
    assert report["detected_license_text"] is None

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "偵測到的字號文字" not in flex_text
    assert "未偵測到明確字號文字" not in flex_text


def test_license_text_present_shows_license_section():
    report = generate_registration_report(
        _pipeline_result(
            {"status": "not_found", "source": None, "product": None, "attempted_sources": ["supabase(connected_no_match)"]},
            text="衛部健食字第A00458號 是合法的嗎",
        )
    )
    assert report["detected_license_text"]

    flex = build_registration_flex(report)
    flex_text = _flex_text(flex)
    assert "偵測到的字號文字" in flex_text
    assert report["detected_license_text"] in flex_text


def test_no_manufacturer_data_hides_manufacturer_section():
    report = generate_registration_report(
        _pipeline_result(
            {"status": "not_found", "source": None, "product": None, "attempted_sources": ["supabase(connected_no_match)"]},
            label_information={},
        )
    )
    assert report["has_manufacturer_info"] is False

    flex = build_registration_flex(report)
    assert "製造商資訊" not in _section_titles(flex)


def test_manufacturer_data_present_shows_manufacturer_section():
    report = generate_registration_report(
        _pipeline_result(
            {"status": "not_found", "source": None, "product": None, "attempted_sources": ["supabase(connected_no_match)"]},
            label_information={"manufacturer": "測試製藥股份有限公司"},
        )
    )
    assert report["has_manufacturer_info"] is True

    flex = build_registration_flex(report)
    assert "製造商資訊" in _section_titles(flex)
    assert "測試製藥股份有限公司" in _flex_text(flex)


def test_found_via_tfda_shows_cache_date_and_source_status():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "found",
                "source": "tfda",
                "product": {
                    "product_name": "測試健康食品",
                    "brand_name": "測試品牌",
                    "license_no": "衛部健食字第X00001號",
                    "certificate_status": "核可",
                    "cache_updated_at": "2026-07-01",
                },
                "attempted_sources": ["supabase(connected_no_match)", "neo4j(connected_no_match)", "tfda"],
            }
        )
    )
    _assert_no_banned_phrases(report)
    assert report["tfda_cache_updated_at"] == "2026-07-01"

    flex = build_registration_flex(report)
    _assert_no_banned_phrases(flex)
    flex_text = _flex_text(flex)
    # Product Verification Presentation Cleanup：TFDA 直接命中沒有 Neo4j
    # source_dataset_id provenance，改用 TFDA 官方公開資料快取交叉核對結果
    # 顯示，快取日期仍必須顯示，但不得再顯示 Supabase／Neo4j 字樣。
    assert "2026-07-01" in flex_text
    assert "核可" in flex_text
    assert "衛部健食字第X00001號" in flex_text
    assert "Supabase" not in flex_text
    assert "Neo4j" not in flex_text


def test_supabase_neo4j_no_match_but_tfda_not_connected_uses_exact_required_message():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "not_found",
                "source": None,
                "product": None,
                "attempted_sources": [
                    "neo4j_product(connected_no_match)",
                    "neo4j_supplement_product(connected_no_match)",
                    "tfda(not_connected)",
                ],
            }
        )
    )
    assert report["conclusion_text"] == (
        "健康食品許可資料、錠狀／膠囊食品查驗登記資料查無相符紀錄，且本次無法完成 TFDA 官方資料查詢，"
        "因此暫時無法確認健康食品核可狀態。"
    )
    # Product Verification Presentation Cleanup：沒有查到任何官方 provenance，
    # 必須顯示誠實的 fallback 文案，不得顯示 Neo4j／Supabase 字樣。
    assert report["source_detail_note"] == "本次尚未取得可驗證的資料來源。"
    assert "Supabase" not in report["source_detail_note"]
    assert "Neo4j" not in report["source_detail_note"]
    _assert_no_banned_phrases(report)

    flex = build_registration_flex(report)
    _assert_no_banned_phrases(flex)


def test_all_three_connected_no_match_keeps_original_message():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "not_found",
                "source": None,
                "product": None,
                "attempted_sources": [
                    "supabase(connected_no_match)",
                    "neo4j(connected_no_match)",
                    "tfda(connected_no_match)",
                ],
            }
        )
    )
    assert report["conclusion_text"] == "目前沒有查到相符的健康食品許可／登記紀錄。這不等於產品違法，也可能屬於一般食品。"
    assert report["registration_verification_status"] == "not_found"
    _assert_does_not_assert_illegality(report)


def test_unavailable_status_does_not_say_never_integrated():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "unavailable",
                "source": None,
                "product": None,
                "attempted_sources": ["supabase(not_connected)", "neo4j(not_connected)", "tfda(not_connected)"],
            }
        )
    )
    _assert_no_banned_phrases(report)
    flex = build_registration_flex(report)
    _assert_no_banned_phrases(flex)


def test_skipped_status_when_no_brand_or_product_identified():
    report = generate_registration_report(
        _pipeline_result({"status": "skipped", "source": None, "product": None, "attempted_sources": []})
    )
    _assert_no_banned_phrases(report)
    flex = build_registration_flex(report)
    _assert_no_banned_phrases(flex)


def test_found_via_supabase_does_not_claim_realtime_official_lookup():
    report = generate_registration_report(
        _pipeline_result(
            {
                "status": "found",
                "source": "supabase",
                "product": {
                    "product_name": "測試健康食品",
                    "brand_name": "測試品牌",
                    "license_no": "衛部健食字第X00002號",
                },
                "attempted_sources": ["supabase"],
            }
        )
    )
    _assert_no_banned_phrases(report)
    flex = build_registration_flex(report)
    _assert_no_banned_phrases(flex)
    assert "衛部健食字第X00002號" in _flex_text(flex)
