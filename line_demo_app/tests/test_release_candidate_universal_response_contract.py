"""Release Candidate R1 — Universal Response Contract。

真實 LINE E2E 發現六個架構層級問題（見完成報告 Section 0-1）：product-name-
only 輸入（例如「威望身寶寧」）仍會掉進 generate_demo_report() 的巨大風險
分析報告，且可能與 Product Verification 的結論互相矛盾；Product Retrieval
仍受品牌否決、缺乏別名查詢、忽略 TFDA Product Registry Sync 新增的欄位；
產品名稱中的行銷詞彙（無加糖／高纖……）可能被誤判成廣告宣稱；找不到官方
資料時的呈現過長；同一產品正反面照片可能被誤判成身分衝突；閒聊／範圍外
訊息會誤入語意萃取→Neo4j→Risk Agent→Flex 整條鏈路。

本輪不建立新的大型意圖分類系統，只在既有 `_build_outgoing_message()` 的
`intent == "general"` 攔截點前加上一層純關鍵字、deterministic 的 Universal
Input Router，並新增 Universal Product Verification 精確／別名感知檢索
（knowledge_retrieval_service.resolve_product_identity_universal()，見
knowledge_retrieval/tests/test_release_candidate_r1_universal_retrieval.py）。

不修改 Neo4j schema／資料、Supabase、tfda_registry_sync.py、tfda_merge_v3/、
interaction_checker.py、CONFLICTS_WITH／HAS_EFFECT 資料、B.3／B.3.1／B.3.2
既有架構、README.md。
"""

import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main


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


def _count_buttons(flex: dict) -> int:
    footer = (flex.get("footer") or {}) if isinstance(flex, dict) else {}
    contents = footer.get("contents") or []
    return len([c for c in contents if isinstance(c, dict) and c.get("type") == "button"])


def _patch_retrieval(monkeypatch, product_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)


def _fake_product_retrieval_not_found(brand_name=None, product_name=None):
    return {
        "status": "not_found", "source": None, "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product", "neo4j_supplement_product"],
    }


def _fake_universal_resolution(result):
    def _fn(candidates, brand_hint=None):
        return result
    return _fn


def _text_pipeline_result(user_text, *, brand=None, product=None, ingredients=None):
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": user_text},
        "tool_stage": {"tool_name": "text_tool", "tool_result": {}, "analysis_text": user_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product, "brand_name": brand,
                "active_or_key_ingredients": ingredients or [],
            },
            "entities": {
                "ingredients": ingredients or [],
                "products": [product] if product else [],
                "brands": [brand] if brand else [],
            },
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _found_universal_result(product: dict, match_type: str = "name_exact") -> dict:
    return {
        "status": "found", "source": "neo4j_universal", "product": product,
        "match_type": match_type, "candidates": [product], "query": {},
        "attempted_sources": ["neo4j_universal"],
    }


# ---------------------------------------------------------------------------
# Section 6, 23-27：Universal Input Router — Casual／Out-of-scope。
# ---------------------------------------------------------------------------


def test_k_greeting_is_text_only_no_neo4j_no_flex(monkeypatch):
    called = {"retrieval": False}

    def _tracking_retrieval(brand_name=None, product_name=None):
        called["retrieval"] = True
        return _fake_product_retrieval_not_found(brand_name, product_name)

    _patch_retrieval(monkeypatch, _tracking_retrieval)
    pipeline_result = _text_pipeline_result("哈囉")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"
    assert called["retrieval"] is False


def test_thanks_is_text_only():
    pipeline_result = _text_pipeline_result("謝謝")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"


def test_capability_question_returns_capability_summary_text():
    pipeline_result = _text_pipeline_result("你可以做什麼")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"
    assert "查詢" in message[1] or "查證" in message[1]


def test_k_out_of_scope_python_request_is_text_only():
    pipeline_result = _text_pipeline_result("幫我寫Python")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"


def test_fatigue_adjacent_short_reply_no_product_recommendation():
    pipeline_result = _text_pipeline_result("今天好累")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"
    assert len(message[1]) < 120
    # 不得主動推薦任何具體產品名稱。
    assert "建議您使用" not in message[1] and "推薦" not in message[1]


def test_existing_general_supplement_need_question_still_works(monkeypatch):
    """Section 24 既有 B.2.8 行為必須凍結：真正的一般保健諮詢（沒有具體
    產品身分）仍要走既有 compact flex，不能被本輪新增的攔截誤傷。
    """
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result("我如果平常有吃魚，還需要另外補充魚油嗎？")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "flex"
    assert message[1] == "一般保健諮詢"


def test_named_product_with_real_question_not_misrouted(monkeypatch):
    """既有 B.2.8 test_a6 場景：帶有具體產品身分＋真正問句（含疑問語氣詞
    「嗎」）時，不得被誤判成 product-name-only。
    """
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result(
        "大研生醫魚油平常吃魚還需要額外補充嗎", brand="大研生醫", product="大研生醫魚油",
    )
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] != "一般保健諮詢"
    assert message[1] != "產品查詢"


# ---------------------------------------------------------------------------
# Section 6-8：_is_product_name_only_query() 單元測試。
# ---------------------------------------------------------------------------


def test_bare_product_name_is_product_name_only():
    label_info = {"product_name": "威望身寶寧", "brand_name": None}
    entities = {"products": ["威望身寶寧"], "brands": []}
    assert main._is_product_name_only_query("威望身寶寧", label_info, entities) is True


@pytest.mark.parametrize("question", [
    "威望身寶寧安全嗎",
    "威望身寶寧可以跟魚油一起吃嗎",
    "威望身寶寧有健康食品許可嗎",
    "威望身寶寧是詐騙嗎",
    "威望身寶寧一天吃幾顆",
])
def test_product_with_real_question_is_not_name_only(question):
    label_info = {"product_name": "威望身寶寧", "brand_name": None}
    entities = {"products": ["威望身寶寧"], "brands": []}
    assert main._is_product_name_only_query(question, label_info, entities) is False


def test_claim_like_words_in_name_do_not_disqualify_name_only():
    """Section 8：產品名稱本身含有「無加糖」「高纖」這類詞彙時，仍然是
    product-name-only（不因為名稱含有行銷詞彙就被誤判成使用者在問廣告
    宣稱是否為真）。
    """
    label_info = {"product_name": "統一陽光無加糖高纖燕麥穀奶", "brand_name": "統一"}
    entities = {"products": ["統一陽光無加糖高纖燕麥穀奶"], "brands": ["統一"]}
    assert main._is_product_name_only_query(
        "統一陽光無加糖高纖燕麥穀奶", label_info, entities
    ) is True


# ---------------------------------------------------------------------------
# Section 42：Function Acceptance Matrix A-K。
# ---------------------------------------------------------------------------


def test_a_weiwang_found_health_food_permit_compact(monkeypatch):
    product = {
        "record_type": "health_food_permit", "product_name": "威望身寶寧",
        "matched_product_name": "威望身寶寧", "applicant": "維達股份有限公司",
        "license_no": "衛署健食字第A00001號", "status_conflict_flag": False,
    }
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal_resolution(_found_universal_result(product)))
    pipeline_result = _text_pipeline_result("威望身寶寧", product="威望身寶寧")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "flex"
    assert message[1] == "產品查詢"
    flex = message[2]
    text = _flex_text(flex)
    assert "衛署健食字第A00001號" in text
    assert "健康食品許可" in text
    assert "目前資訊不足暫時無法判斷是否適合食用" not in text
    assert "詢問醫師" not in text
    assert _count_buttons(flex) <= 3


def test_b_new_registry_product_no_false_advertising_risk(monkeypatch):
    product = {
        "record_type": "health_food_permit", "product_name": "統一陽光無加糖高纖燕麥穀奶",
        "matched_product_name": "統一陽光無加糖高纖燕麥穀奶", "applicant": "統一企業股份有限公司",
        "license_no": "衛部健食字第A00471號", "status_conflict_flag": False,
    }
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal_resolution(_found_universal_result(product)))
    pipeline_result = _text_pipeline_result("統一陽光無加糖高纖燕麥穀奶", product="統一陽光無加糖高纖燕麥穀奶", brand="統一")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "產品查詢"
    text = _flex_text(message[2])
    assert "衛部健食字第A00471號" in text
    for forbidden in ("廣告風險", "宣稱疑慮", "詐騙"):
        assert forbidden not in text


def test_c_dakejin_raw_candidate_survives_brand_split(monkeypatch):
    product = {
        "record_type": "tablet_capsule_registration", "name_zh": "大可金納豆軟膠囊",
        "matched_product_name": "大可金納豆軟膠囊", "applicant": "大可金股份有限公司",
        "license_no": "1046037018", "status_conflict_flag": False,
    }
    captured_candidates = {}

    def _resolver(candidates, brand_hint=None):
        captured_candidates["candidates"] = candidates
        return _found_universal_result(product)

    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _resolver)
    # 模擬 GPT 把「大可金納豆軟膠囊」拆成 brand=「大可金」／product=「納豆
    # 軟膠囊」，raw text 仍是完整原始字串。
    pipeline_result = _text_pipeline_result("大可金納豆軟膠囊", brand="大可金", product="納豆軟膠囊")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert "大可金納豆軟膠囊" in captured_candidates["candidates"]
    assert message[1] == "產品查詢"
    text = _flex_text(message[2])
    assert "1046037018" in text
    # STATE B：必須明確標示「這不等於健康食品許可，也不代表已核准保健
    # 功效」，不能只顯示查到登記紀錄卻不附上這個限定說明。
    assert "這不等於健康食品許可" in text
    assert "不代表已核准保健功效" in text


def test_d_guangchuan_alias_resolves_to_current_name(monkeypatch):
    product = {
        "record_type": "health_food_permit", "product_name": "光泉活菌牛乳",
        "matched_product_name": "光泉活菌牛乳", "applicant": "光泉牧場股份有限公司",
        "license_no": "衛署健食字第A00138號", "status_conflict_flag": False,
    }
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        _fake_universal_resolution(_found_universal_result(product, match_type="alias_exact")),
    )
    pipeline_result = _text_pipeline_result("光泉活菌鮮乳", product="光泉活菌鮮乳")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "產品查詢"
    text = _flex_text(message[2])
    assert "光泉活菌牛乳" in text
    assert "衛署健食字第A00138號" in text
    assert "已透過舊品名找到目前官方紀錄" in text


def test_e_weilikang_status_conflict_no_false_certainty(monkeypatch):
    product = {
        "record_type": "tablet_capsule_registration", "name_zh": "維力康膠囊",
        "matched_product_name": "維力康膠囊", "applicant": "某生技股份有限公司",
        "license_no": "1050000000", "status_conflict_flag": True,
        "certificate_status": "核可", "status_suffix_raw": "(本證失效)",
    }
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal_resolution(_found_universal_result(product)))
    pipeline_result = _text_pipeline_result("維力康膠囊", product="維力康膠囊")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "產品查詢"
    text = _flex_text(message[2])
    assert "官方狀態欄位存在不一致" in text
    assert "核可" in text and "本證失效" in text
    assert "目前核可" not in text.replace("依擷取日狀態：核可", "")
    assert "已失效" not in text


def test_f_unknown_product_with_package_evidence_still_answers(monkeypatch):
    _patch_retrieval(monkeypatch)
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        _fake_universal_resolution({
            "status": "not_found", "source": None, "product": None, "match_type": None,
            "candidates": [], "query": {}, "message": "not found",
        }),
    )
    pipeline_result = _text_pipeline_result("某完全陌生的保健產品ABC123", product="某完全陌生的保健產品ABC123")
    pipeline_result["combined_semantic_result"]["label_information"]["warnings"] = ["孕婦不宜"]
    pipeline_result["combined_semantic_result"]["label_information"]["active_or_key_ingredients"] = ["維生素C"]
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "產品查詢"
    text = _flex_text(message[2])
    assert "違法" not in text or "不代表產品違法" in text
    assert "不安全" not in text or "不代表產品" in text


def test_g_poor_evidence_insufficient_short_next_step(monkeypatch):
    _patch_retrieval(monkeypatch)
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        _fake_universal_resolution({
            "status": "not_found", "source": None, "product": None, "match_type": None,
            "candidates": [], "query": {}, "message": "not found",
        }),
    )
    pipeline_result = _text_pipeline_result("某完全陌生的保健產品ABC123", product="某完全陌生的保健產品ABC123")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "產品查詢"
    flex = message[2]
    assert _count_buttons(flex) <= 2


def test_i_fish_oil_red_yeast_interaction_regression():
    from intent_classifier import classify_intent
    assert classify_intent("魚油跟紅麴可以一起吃嗎") == "interaction_query"


def test_j_greeting_regression_text_only():
    pipeline_result = _text_pipeline_result("哈囉")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"


def test_k_out_of_scope_regression_text_only():
    pipeline_result = _text_pipeline_result("幫我寫Python")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "text"


# ---------------------------------------------------------------------------
# Section 41：Primary Flex 結構限制。
# ---------------------------------------------------------------------------


def test_found_flex_disclaimer_appears_exactly_once(monkeypatch):
    product = {
        "record_type": "health_food_permit", "product_name": "威望身寶寧",
        "matched_product_name": "威望身寶寧", "applicant": "維達股份有限公司",
        "license_no": "衛署健食字第A00001號", "status_conflict_flag": False,
    }
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal_resolution(_found_universal_result(product)))
    pipeline_result = _text_pipeline_result("威望身寶寧", product="威望身寶寧")
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    text = _flex_text(message[2])
    assert text.count("查到官方許可不代表一定適合每一位使用者。") == 1


# ---------------------------------------------------------------------------
# Section 18-22：Multimodal Same-Product Contract（三多前後標範例）。
# ---------------------------------------------------------------------------


def _merge_two(brand_a, product_a, brand_b, product_b, ing_a=None, ing_b=None, net_content_a=None, net_content_b=None):
    bundle = pmb.create_bundle("u1")
    label_a = {"brand_name": brand_a, "product_name": product_a, "active_or_key_ingredients": ing_a or []}
    if net_content_a:
        label_a["net_content"] = net_content_a
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information=label_a, entities={}, raw_analysis_text="",
    )
    label_b = {"brand_name": brand_b, "product_name": product_b, "active_or_key_ingredients": ing_b or []}
    if net_content_b:
        label_b["net_content"] = net_content_b
    pmb.append_image_item(
        bundle, input_type="image", semantic_result={}, label_information=label_b, entities={}, raw_analysis_text="",
    )
    return multimodal_merge.merge_bundle_items(bundle)


def test_sentosa_trademark_symbol_brand_variation_is_same_brand():
    assert multimodal_merge._brand_values_compatible("三多 SENTOSA", "三多®") is True
    assert multimodal_merge._brand_values_compatible("三多 SENTOSA", "SENTOSA") is True
    assert multimodal_merge._brand_values_compatible("三多®", "三多") is True


def test_sentosa_front_back_same_product_not_identity_conflict():
    merged = _merge_two(
        "三多 SENTOSA", "女性B群+鐵錠",
        "三多®", "女性B群+鐵鎂糖衣錠",
        ing_a=["生物素", "鐵"], ing_b=["維生素B1", "維生素B2", "生物素", "葡萄糖酸亞鐵", "氧化鎂"],
        net_content_a="60錠", net_content_b="60錠",
    )
    assert merged["identity_conflicts"] == []
    assert merged["identity_conflict_level"] == "none"
    # 合併後應採用較完整的正式名稱（背面）。
    assert "鎂" in (merged["merged_product_identity"] or "") or "糖衣" in (merged["merged_product_identity"] or "")


def test_different_brand_completely_unrelated_still_conflicts():
    """Section 18 的放寬只適用於 token 相容（其中一者是另一者的子集合），
    完全不相關的品牌名稱仍必須維持既有 conflict 判斷，不能被過度放寬。
    """
    assert multimodal_merge._brand_values_compatible("三多", "光泉") is False


def test_true_hard_conflict_different_core_still_conflicts():
    """Section 22：魚油 vs 葉黃素這種核心成分完全不同的產品，即使品牌
    相同，也必須維持 hard conflict，不能被本輪任何放寬影響。
    """
    merged = _merge_two(
        "同品牌", "魚油", "同品牌", "葉黃素",
        ing_a=["Omega-3", "DHA"], ing_b=["葉黃素", "玉米黃素"],
    )
    assert merged["identity_conflict_level"] == "hard"


def test_true_hard_conflict_fish_oil_vs_b_complex():
    merged = _merge_two(
        "同品牌", "魚油", "同品牌", "B群錠",
        ing_a=["Omega-3", "DHA"], ing_b=["維生素B1", "維生素B6", "維生素B12"],
    )
    assert merged["identity_conflict_level"] == "hard"


# ---------------------------------------------------------------------------
# Section 43：No Hardcoded Acceptance Products。
# ---------------------------------------------------------------------------


_ACCEPTANCE_PRODUCT_NAMES = ["威望", "統一", "大可金", "光泉", "維力康", "三多", "魚油", "紅麴"]
_PRODUCTION_FILES_TO_SCAN = [
    "main.py", "report_agent.py", "templates.py", "multimodal_merge.py",
]


def test_no_hardcoded_acceptance_products_in_production_code():
    """本輪驗收案例（威望身寶寧／統一陽光.../大可金納豆軟膠囊／光泉活菌.../
    維力康膠囊／三多 SENTOSA／魚油／紅麴）只能出現在測試 fixture／註解裡，
    production 邏輯（if/elif 條件判斷）不得對這些字串做特殊分支處理。
    """
    pattern = re.compile(
        r'(if|elif)\s+.*(?:==|in)\s*[\'"](?:' + "|".join(_ACCEPTANCE_PRODUCT_NAMES) + r')'
    )
    for filename in _PRODUCTION_FILES_TO_SCAN:
        path = BASE_DIR / filename
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            match = pattern.search(line)
            assert not match, f"{filename}:{line_no} 疑似對驗收案例產品名稱做硬編碼特殊分支：{line.strip()}"
