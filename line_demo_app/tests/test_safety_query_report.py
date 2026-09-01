"""迴歸測試：safety_query（「這樣能吃嗎／安全嗎」類提問）不可以輸出「建議可以
安心食用」這類肯定安全的結論，除非有明確的風險／交互作用證據需要示警。

第一輪失敗案例：「大研生醫葉黃素可以吃嗎」——語意萃取只從使用者自己的問句抽到
一句普通宣稱（沒有紅旗、沒有高/中風險關鍵字），資料庫三個來源也都查無這項產品，
但原本的邏輯只要「有抽到任何一句宣稱」就會把 risk_level 定為 low，導致誤判成
「安全」。使用者輸入的產品名稱／成分不能被當作已驗證資料，因此在沒有 retrieval
evidence 支持的情況下，必須改顯示「資料不足，無法判定」的固定文字。

第二輪失敗案例：「查到產品就允許回答安心食用」——product_retrieval_stage.status
== "found" 只能證明資料庫裡有這項產品，不能證明適合個人食用；沒有明確風險或
交互作用證據時，一律不可以輸出「安心食用」「放心食用」「確認安全」「沒有風險」，
改顯示「已找到相符的產品資料，但是否適合個人食用仍需考量健康狀況、用藥及攝取量，
請向醫師或藥師確認。」

這裡新增的 generate_safety_query_report() 只包一層在 generate_demo_report()
外面，不修改 generate_demo_report() 本身；claim_analysis_query／general 兩個
意圖繼續直接呼叫 generate_demo_report()，行為完全不變（見
test_claim_analysis_and_general_intents_still_use_unwrapped_generate_demo_report）。
"""

from line_demo_app.report_agent import (
    generate_demo_report,
    generate_safety_query_report,
    SAFETY_QUERY_PRODUCT_FOUND_NO_RISK_EVIDENCE_MESSAGE,
)

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "目前缺乏足夠的產品成分、健康狀況與用藥資訊，無法直接判定是否適合食用，請向醫師或藥師確認。"
)

# 規則 3：safety_query 一律禁止輸出這幾種肯定安全的措辭。
BANNED_CONFIDENT_SAFE_PHRASES = ["安心食用", "放心食用", "確認安全", "沒有風險"]


def _low_risk_unverified_claim_pipeline_result(retrieval_status: str = "not_found") -> dict:
    """複現失敗案例：使用者自己問「XX可以吃嗎」，語意萃取抽到一句無風險旗標的
    普通宣稱，且資料庫三個來源都查無這項產品（或未辨識到品牌/品名而略過查詢）。
    """
    return {
        "combined_semantic_result": {
            "combined_claims": [
                {
                    "claim": {
                        "claim_category": "general_promotion",
                        "certainty_level": "unclear",
                        "possible_red_flags": ["none"],
                        "claim_text": "大研生醫葉黃素是否可以食用",
                    }
                }
            ],
            "entities": {},
            "label_information": {
                "product_name": "葉黃素",
                "brand_name": "大研生醫",
                "active_or_key_ingredients": ["葉黃素"],
            },
        },
        "product_retrieval_stage": {
            "status": retrieval_status,
            "source": None,
            "product": None,
            "attempted_sources": [
                "supabase(connected_no_match)",
                "neo4j(connected_no_match)",
                "tfda(connected_no_match)",
            ],
        },
    }


def _no_claims_pipeline_result() -> dict:
    return {
        "semantic_extraction_stage": {"semantic_result": {"extracted_information": {"claims": []}}},
        "product_retrieval_stage": {
            "status": "skipped",
            "source": None,
            "product": None,
            "attempted_sources": [],
        },
    }


def _high_risk_pipeline_result() -> dict:
    return {
        "combined_semantic_result": {
            "combined_claims": [
                {
                    "claim": {
                        "claim_category": "disease_treatment",
                        "possible_red_flags": ["medical_treatment_claim"],
                        "claim_text": "This product can cure chronic disease.",
                    }
                }
            ]
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)"],
        },
    }


def _found_via_database_pipeline_result() -> dict:
    """Supabase 有找到真實產品資料，但沒有任何風險或交互作用證據的情境。

    product found 只能證明資料庫裡有這項產品，不能證明適合個人食用，
    這種情況下必須改顯示規則 5 的固定文字，不可以輸出「安心食用」。
    """
    return {
        "combined_semantic_result": {
            "combined_claims": [
                {
                    "claim": {
                        "claim_category": "general_promotion",
                        "certainty_level": "unclear",
                        "possible_red_flags": ["none"],
                        "claim_text": "大研生醫葉黃素是否可以食用",
                    }
                }
            ],
            "entities": {},
            "label_information": {"product_name": "葉黃素", "brand_name": "大研生醫"},
        },
        "product_retrieval_stage": {
            "status": "found",
            "source": "supabase",
            "product": {
                "product_name": "葉黃素",
                "brand_name": "大研生醫",
                "license_no": "衛部健食字第X00003號",
                "ingredients": ["葉黃素"],
            },
            "attempted_sources": ["supabase"],
        },
    }


def _low_severity_interaction_pipeline_result() -> dict:
    """有交互作用證據，但嚴重程度只是 low，risk_level 因此可能仍是 low。

    即使如此，只要有交互作用證據（規則 4），就不可以讓「低風險→安心食用」的
    措辭外露（規則 3），必須顯示交互作用相關的示警文字。
    """
    return {
        "combined_semantic_result": {
            "combined_claims": [],
            "entities": {},
            "label_information": {"product_name": "魚油", "brand_name": None},
        },
        "knowledge_retrieval_stage": {
            "status": "partial",
            "result": {
                "interaction_results": [
                    {
                        "subject": "魚油",
                        "object": "茶",
                        "severity": "low",
                        "reason_mechanism": "單寧酸與咖啡因會影響吸收效果",
                    }
                ]
            },
        },
        "product_retrieval_stage": {
            "status": "not_found",
            "source": None,
            "product": None,
            "attempted_sources": ["supabase(connected_no_match)"],
        },
    }


def test_three_sources_not_found_does_not_claim_safe_to_eat():
    report = generate_safety_query_report(_low_risk_unverified_claim_pipeline_result("not_found"))
    for phrase in BANNED_CONFIDENT_SAFE_PHRASES:
        assert phrase not in report["conclusion_text"]
        assert phrase not in report["ai_summary"]
    assert report["conclusion_text"] == INSUFFICIENT_EVIDENCE_MESSAGE


def test_no_brand_or_product_identified_also_shows_insufficient_evidence_message():
    """沒有抽到任何宣稱（risk_level 原本就是 unknown）時，一樣要用規則 3 的固定文字。"""
    report = generate_safety_query_report(_no_claims_pipeline_result())
    assert report["conclusion_text"] == INSUFFICIENT_EVIDENCE_MESSAGE
    for phrase in BANNED_CONFIDENT_SAFE_PHRASES:
        assert phrase not in report["conclusion_text"]


def test_skipped_retrieval_status_also_shows_insufficient_evidence_message():
    """略過查詢（未辨識出品牌/品名）時，同樣不能因為使用者自己的問句而判定安全。"""
    report = generate_safety_query_report(_low_risk_unverified_claim_pipeline_result("skipped"))
    assert report["conclusion_text"] == INSUFFICIENT_EVIDENCE_MESSAGE


def test_clear_high_risk_evidence_still_shows_risk():
    """有明確警示證據（高風險宣稱類別／紅旗）時，仍必須顯示風險，不可以被本次修正誤蓋掉。"""
    report = generate_safety_query_report(_high_risk_pipeline_result())
    assert report["risk_level"] == "high"
    assert report["conclusion_text"] != INSUFFICIENT_EVIDENCE_MESSAGE
    assert "謹慎" in report["conclusion_text"] or "風險" in report["conclusion_text"]


def test_product_found_without_risk_evidence_does_not_claim_safe_to_eat():
    """驗收：product found + 無風險證據 → 不得回答安心食用，改用規則 5 的固定文字。

    product_retrieval_stage.status == "found" 只能證明資料庫裡有這項產品，
    不能證明適合個人食用（規則 2），沒有明確風險或交互作用證據時一律禁止輸出
    「安心食用」等肯定結論（規則 3）。
    """
    report = generate_safety_query_report(_found_via_database_pipeline_result())
    assert report["risk_level"] == "low"
    assert report["conclusion_text"] == SAFETY_QUERY_PRODUCT_FOUND_NO_RISK_EVIDENCE_MESSAGE
    assert report["ai_summary"] == SAFETY_QUERY_PRODUCT_FOUND_NO_RISK_EVIDENCE_MESSAGE
    for phrase in BANNED_CONFIDENT_SAFE_PHRASES:
        assert phrase not in report["conclusion_text"]
        assert phrase not in report["ai_summary"]


def test_low_severity_interaction_evidence_still_shows_warning_not_safe_conclusion():
    """驗收：有交互作用／警示證據 → 顯示風險，即使嚴重程度只是 low（risk_level
    因此可能仍是 low），也不可以讓「安心食用」外露。
    """
    report = generate_safety_query_report(_low_severity_interaction_pipeline_result())
    assert report["interaction_warnings"]
    for phrase in BANNED_CONFIDENT_SAFE_PHRASES:
        assert phrase not in report["conclusion_text"]
        assert phrase not in report["ai_summary"]
    assert report["conclusion_text"] != INSUFFICIENT_EVIDENCE_MESSAGE
    assert report["conclusion_text"] != SAFETY_QUERY_PRODUCT_FOUND_NO_RISK_EVIDENCE_MESSAGE
    assert "需要留意" in report["conclusion_text"]


def test_claim_analysis_and_general_intents_still_use_unwrapped_generate_demo_report():
    """規則 6：不修改其他報告。claim_analysis_query／general 直接呼叫
    generate_demo_report()，這個函式本身的行為（包含這次修正前的舊行為）不可以被動到。
    """
    report = generate_demo_report(_low_risk_unverified_claim_pipeline_result("not_found"))
    assert report["risk_level"] == "low"
    assert "安心食用" in report["conclusion_text"]


def test_main_report_builders_rewires_safety_and_claim_analysis():
    """main.py 是以 bare import 載入 report_agent（跟 line_demo_app.report_agent 是
    sys.modules 裡不同的模組實例），這裡用函式名稱比對，避免因為雙重載入造成
    物件 identity 不同而誤判。

    RA-3 Section 4／5 intentional behavior change：safety_query／
    claim_analysis_query 都不得再用 build_risk_report_flex() 當 Primary
    presentation（完整風險報告卡答非所問的根因）。舊版本測試預期
    claim_analysis_query 仍是 generate_demo_report／build_risk_report_flex
    ——這正是 RA-3 稽核出的問題，現在改成專屬的 generate_claim_analysis_
    report／build_claim_analysis_flex；generate_demo_report() 本身完全
    未被修改，claim_analysis_query 新的 report_fn 只是在它之上多包一層
    （見 report_agent.generate_claim_analysis_report()）。

    Final Real-LINE Acceptance Defect C intentional behavior change：
    「general」是 REPORT_BUILDERS 裡最後一個還指向 build_risk_report_flex()
    的意圖，本輪也改成專屬的 generate_general_query_report()／
    build_general_query_flex()，理由與 safety_query／claim_analysis_query
    相同——generate_demo_report() 本身的風險計分／證據判斷邏輯完全保留，
    只是不再是任何 REPORT_BUILDERS Primary 的選擇（見
    test_final_acceptance_verification_and_compact_primary.py 的完整
    contract 測試）。
    """
    import sys
    from pathlib import Path

    base_dir = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(base_dir))
    from main import REPORT_BUILDERS

    assert REPORT_BUILDERS["safety_query"][0].__name__ == "generate_safety_query_report"
    assert REPORT_BUILDERS["safety_query"][1].__name__ == "build_safety_query_flex"
    assert REPORT_BUILDERS["claim_analysis_query"][0].__name__ == "generate_claim_analysis_report"
    assert REPORT_BUILDERS["claim_analysis_query"][1].__name__ == "build_claim_analysis_flex"
    assert REPORT_BUILDERS["general"][0].__name__ == "generate_general_query_report"
    assert REPORT_BUILDERS["general"][1].__name__ == "build_general_query_flex"
