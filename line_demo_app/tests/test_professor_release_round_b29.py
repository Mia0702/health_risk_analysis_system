"""Professor Release Round B.2.9 — Generic Product Safety, Contextual Product
Effects, Foreign Regulatory Scope & Compact Evidence UX。

真實 LINE E2E 發現五個問題（詳見本輪 ticket Section 0）：

A. 「我平常有在吃魚，還需要另外吃魚油嗎？」：語意萃取有時把「魚油」放進
   entities.products（而不是 entities.ingredients），導致
   _has_reasonable_product_identity() 誤判成已辨識到具體產品身分，跳過
   一般保健諮詢攔截，最終讓 Product Retrieval 用「魚油」查到多筆不相關
   候選、選第一筆當作 retrieved_product（例如「威望高濃度魚油」）。

B. WAKAMOTO 圖片＋「這算是保健食品嗎？功效是什麼」：B.2.8 只認
   _DEICTIC_PRODUCT_TERMS 這 3 種指示代名詞，使用者常省略主詞（「那功效
   呢」「有什麼效果」），需要更廣的、依賴上下文的判斷。

C／D. 複合問句必須同時回答「分類／台灣官方查證結果」與「包裝標示用途／
   功效」，包裝標示用詞必須是「包裝標示」，不是「官方核准功效」。

F. 海外法規合法醫療用語（例如「指定医薬部外品」包裝上的「消化不良」）
   不得被台灣食品廣告誇大宣稱規則自動判定高風險。

H／I. 成分作用卡「作用：作用資訊：」重複標籤、多個 not_found 成分逐項
   重複樣板文字、功效卡主卡直接顯示完整網址，皆需精簡。

本輪原則：不修改 interaction_checker.py／interaction_context_classifier.py
核心／Neo4j 與 Supabase schema／HAS_EFFECT 正式資料／Golden Evaluation
dataset／Profile／Scam engine／URL target-scoping／Multi-image lifecycle／
Flex scaling／不匯入 TFDA CSV／不 hardcode WAKAMOTO 或「威望高濃度魚油」
做為業務邏輯／不自行擇一多候選產品／不把泛用成分當成確切產品身分。

Product Retrieval Bridge（extract_brand_and_product／
_is_specific_product_identity）與 knowledge_retrieval_service.retrieve_product_info()
的多候選 ambiguous 判斷屬於既有測試慣例分別放在
research_pipeline/tests/test_product_identity_fallback.py 與
knowledge_retrieval/tests/test_neo4j_product_retrieval.py（避免兩個
sibling 專案都使用裸模組名稱 `src` 造成的 import 衝突），本檔案聚焦
line_demo_app 內的 routing／presentation 層測試。
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest

import analysis_context
import pending_multimodal_bundle as pmb
import multimodal_merge
import main
import report_agent
import templates
import researcher_agent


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


def _push_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "push_text", lambda user_id, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda user_id, alt, flex: sent.append(("flex", alt, flex)))
    return sent


def _reply_capture(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "reply_text", lambda token, text: sent.append(("text", text)))
    monkeypatch.setattr(main, "reply_flex", lambda token, alt, flex: sent.append(("flex", alt, flex)))
    return sent


class _FakeBackgroundTasks:
    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _fake_product_retrieval_not_found(brand_name=None, product_name=None):
    return {
        "status": "not_found", "source": None, "product": None,
        "query": {"brand_name": brand_name, "product_name": product_name},
        "attempted_sources": ["neo4j_product", "neo4j_supplement_product"],
    }


def _fake_knowledge_retrieval_disabled(semantic_input, save_outputs=False):
    return {"knowledge_status": "disabled", "interaction_results": [], "query": {"subjects": [], "objects": []}}


def _patch_retrieval(monkeypatch, product_fn=None, knowledge_fn=None):
    monkeypatch.setattr(main, "run_product_retrieval", product_fn or _fake_product_retrieval_not_found)
    monkeypatch.setattr(main, "run_knowledge_retrieval", knowledge_fn or _fake_knowledge_retrieval_disabled)


def _fake_question_semantic_extraction(monkeypatch, entities_by_question=None):
    def _fake_analyze(user_input, include_knowledge_retrieval=None):
        entities = (entities_by_question or {}).get(
            user_input, {"products": [], "brands": [], "ingredients": []}
        )
        return {"combined_semantic_result": {"label_information": {}, "entities": entities, "claims": []}}

    monkeypatch.setattr(main, "analyze_user_text_or_link", _fake_analyze)


def _text_pipeline_result_with_entities(
    user_text, *, product_name=None, brand_name=None, products=None, brands=None, ingredients=None
):
    """與 b28 的 _text_pipeline_result() 不同：這裡可以獨立控制
    label_information（官方／OCR 已核對欄位）與 entities（語意萃取原始
    辨識結果）——真實案例的核心正是兩者會不一致（entities.products 有值，
    但 label_information.product_name 是 None），既有測試 helper 無法重現。
    """
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": user_text},
        "tool_stage": {"tool_name": "text_tool", "tool_result": {}, "analysis_text": user_text},
        "combined_semantic_result": {
            "label_information": {
                "product_name": product_name, "brand_name": brand_name,
                "active_or_key_ingredients": ingredients or [],
            },
            "entities": {
                "ingredients": ingredients or [],
                "products": products if products is not None else ([product_name] if product_name else []),
                "brands": brands if brands is not None else ([brand_name] if brand_name else []),
            },
            "claims": [],
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }


def _run_wakamoto_bundle(monkeypatch, user_text="這算是保健食品嗎？功效是什麼？"):
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    main._handle_multimodal_image_receipt(
        "u1",
        {
            "pipeline": {"input_type": "image"},
            "original_input": {"image_path": "img.jpg"},
            "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "強力わかもと わかもと製薬 医薬部外品"},
            "combined_semantic_result": {
                "label_information": {
                    "product_name": "強力わかもと", "brand_name": "わかもと製薬",
                    "active_or_key_ingredients": ["アスペルギルス・オリゼーNK菌培養末"],
                },
                "entities": {"ingredients": ["アスペルギルス・オリゼーNK菌培養末"]},
                "claims": [],
            },
            "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
        },
    )
    bundle = pmb.get_active_bundle_for_owner("u1")
    _reply_capture(monkeypatch)
    main._handle_multimodal_text_message("u1", user_text, bundle, "token", _FakeBackgroundTasks())
    push_sent = _push_capture(monkeypatch)
    main._handle_multimodal_bundle_postback(
        "start_multimodal_analysis", bundle["bundle_id"], "u1", "tok", _FakeBackgroundTasks()
    )
    return push_sent


def _foreign_medical_wording_pipeline_result(*, extra_high_keyword: str | None = None, foreign_evidence=True):
    claim_text = "有助於改善消化不良、便秘、整腸問題"
    if extra_high_keyword:
        claim_text += extra_high_keyword
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"text": claim_text},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {
                            "claim_text": claim_text,
                            "claim_category": "disease_treatment",
                            "certainty_level": "absolute",
                            "possible_red_flags": ["medical_treatment_claim"],
                        }
                    ],
                    "label_information": {"product_name": "強力わかもと", "brand_name": "わかもと製薬"},
                    "entities": {"products": ["強力わかもと"], "brands": ["わかもと製薬"]},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "not_found", "source": None, "product": None, "attempted_sources": [],
        },
        "knowledge_retrieval_stage": {
            "enabled": True,
            "status": "not_found",
            "result": {
                "query": {"subjects": [], "objects": [], "raw_text": claim_text},
                "interaction_results": [], "potential_interactions": [],
                "assessed_interactions": [], "confirmed_interactions": [],
                "interaction_context_status": "product_only",
                "interaction_risk_scope": "informational",
                "user_mentioned_items": [], "confirmed_user_items": [],
                "negated_user_items": [], "requested_pair_items": [],
            },
            "error": None,
        },
        "multimodal_bundle_stage": (
            {
                "foreign_product_evidence": {
                    "jurisdiction": None,
                    "classification": "指定医薬部外品",
                    "source_type": "package_observation",
                    "source_url": None,
                    "verification_status": "observed_on_package",
                }
            }
            if foreign_evidence
            else {}
        ),
    }


# ---------------------------------------------------------------------------
# A. Generic contamination（測項 1-5）
# ---------------------------------------------------------------------------


def test_a1_bare_generic_ingredient_in_products_is_not_reasonable_identity():
    label_info = {"brand_name": None, "product_name": None}
    entities = {"products": ["魚油"], "brands": [], "ingredients": []}
    assert main._has_only_generic_ingredient_product_signal(label_info, entities) is True


def test_a2_generic_ingredient_with_brand_is_not_treated_as_generic_only():
    label_info = {"brand_name": None, "product_name": None}
    entities = {"products": ["魚油"], "brands": ["威望"], "ingredients": []}
    assert main._has_only_generic_ingredient_product_signal(label_info, entities) is False


def test_a3_fish_oil_question_with_contaminated_entities_gets_compact_answer(monkeypatch):
    """真實案例重現：entities.products=["魚油"]，label_information 完全是
    None——這是本輪要修的核心污染情境，必須攔截成一般保健諮詢精簡卡，
    不得落入完整風險報告、也不得提及任何具體候選產品名稱。
    """
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result_with_entities(
        "我平常有在吃魚，還需要另外吃魚油嗎？", products=["魚油"]
    )
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[0] == "flex"
    assert message[1] == "一般保健諮詢"
    text = _flex_text(message[2])
    assert "威望" not in text
    assert "魚油" not in text or "是否需要補充" in text


def test_a4_generic_ingredient_with_real_brand_is_not_intercepted(monkeypatch):
    """entities.products 有品牌陪同（例如「大研生醫魚油」）時，代表這是
    一個具體產品，不得誤觸一般保健諮詢攔截，維持既有 pipeline 正常處理。
    """
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result_with_entities(
        "我平常有在吃魚，還需要另外補充大研生醫魚油嗎？",
        products=["魚油"], brands=["大研生醫"],
    )
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] != "一般保健諮詢"


def test_a5_empty_entities_products_regression_still_works(monkeypatch):
    """既有情境（entities.products 完全是空的）迴歸：攔截行為必須維持不變。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result_with_entities(
        "我如果平常有吃魚，還需要另外補充魚油嗎？", products=[]
    )
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "一般保健諮詢"


# ---------------------------------------------------------------------------
# B. WAKAMOTO contextual effect（測項 6-12）
# ---------------------------------------------------------------------------


def _bundle_and_pipeline_for(question_text: str):
    merged = {
        "merged_product_identity": "強力わかもと",
        "merged_brand_identity": "わかもと製薬",
        "question_text": question_text,
        "active_or_key_ingredients": ["アスペルギルス・オリゼーNK菌培養末"],
        "product_candidates": ["強力わかもと"],
        "brand_candidates": ["わかもと製薬"],
    }
    pipeline_result = {
        "combined_semantic_result": {
            "entities": {"ingredients": ["アスペルギルス・オリゼーNK菌培養末"], "products": [], "brands": []}
        }
    }
    return merged, pipeline_result


def test_b6_no_subject_question_is_recognized_as_product_level(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    merged, pipeline_result = _bundle_and_pipeline_for("這算是保健食品嗎？功效是什麼？")
    assert main._is_contextual_product_level_question(
        merged["question_text"], merged, pipeline_result
    ) is True


def test_b7_elliptical_that_effect_question_is_recognized(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    merged, pipeline_result = _bundle_and_pipeline_for("那功效呢")
    assert main._is_contextual_product_level_question(
        merged["question_text"], merged, pipeline_result
    ) is True


def test_b8_what_effect_does_it_have_is_recognized(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    merged, pipeline_result = _bundle_and_pipeline_for("有什麼效果")
    assert main._is_contextual_product_level_question(
        merged["question_text"], merged, pipeline_result
    ) is True


def test_b9_deictic_it_still_recognized(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    merged, pipeline_result = _bundle_and_pipeline_for("它是做什麼的")
    assert main._is_contextual_product_level_question(
        merged["question_text"], merged, pipeline_result
    ) is True


def test_b10_question_naming_other_ingredient_is_not_misclassified(monkeypatch):
    """「紅麴的功效是什麼」實際上在問紅麴這個成分，不是這個 bundle 的產品
    本身，即使字面含有「功效是什麼」也不得誤判為 product-level 問題。
    """
    merged, _ = _bundle_and_pipeline_for("紅麴的功效是什麼")
    pipeline_result = {
        "combined_semantic_result": {
            "entities": {"ingredients": ["紅麴"], "products": [], "brands": []}
        }
    }
    assert main._is_contextual_product_level_question(
        merged["question_text"], merged, pipeline_result
    ) is False


def test_b11_end_to_end_that_effect_question_routes_to_product_card(monkeypatch):
    push_sent = _run_wakamoto_bundle(monkeypatch, user_text="那功效呢")
    kind, alt, flex = push_sent[0]
    assert alt == "保健食品查詢"
    text = _flex_text(flex)
    assert "尚未收錄足夠" not in text


def test_b12_end_to_end_what_effect_question_routes_to_product_card(monkeypatch):
    push_sent = _run_wakamoto_bundle(monkeypatch, user_text="有什麼效果")
    kind, alt, flex = push_sent[0]
    assert alt == "保健食品查詢"


# ---------------------------------------------------------------------------
# C. Foreign regulatory scope（測項 13-16）
# ---------------------------------------------------------------------------


def test_c13_foreign_evidence_sets_scope_to_foreign_regulated_product():
    pipeline_result = _foreign_medical_wording_pipeline_result()
    scope = report_agent._determine_risk_regulatory_scope(pipeline_result)
    assert scope == "foreign_regulated_product"


def test_c14_no_foreign_evidence_defaults_to_taiwan_food():
    pipeline_result = _foreign_medical_wording_pipeline_result(foreign_evidence=False)
    scope = report_agent._determine_risk_regulatory_scope(pipeline_result)
    assert scope == "taiwan_food"


def test_c15_foreign_legal_medical_wording_not_auto_high_risk():
    """「指定医薬部外品」包裝上的「消化不良／便秘／整腸」等合法海外醫療
    用語，不得單純因為 medical_treatment_claim／disease_treatment 就被判定
    為高風險——這是海外法規分類下的合法用語，不是台灣食品廣告誇大宣稱。
    """
    pipeline_result = _foreign_medical_wording_pipeline_result()
    report = report_agent.generate_demo_report(pipeline_result)
    assert report["risk_level"] != "high"
    assert report["risk_regulatory_scope"] == "foreign_regulated_product"


def test_c16_absolute_exaggeration_claim_still_high_risk_regardless_of_scope():
    """即使是海外法規分類產品，真正的誇大絕對化字眼（例如「保證有效」）
    仍必須維持高風險，不得因為海外法規分類就一併豁免。
    """
    pipeline_result = _foreign_medical_wording_pipeline_result(extra_high_keyword="，保證有效")
    report = report_agent.generate_demo_report(pipeline_result)
    assert report["risk_level"] == "high"


# ---------------------------------------------------------------------------
# D. Compact presentation（測項 17-22）
# ---------------------------------------------------------------------------


def test_d17_effect_not_collected_note_has_no_duplicate_label_prefix():
    assert not report_agent.EFFECT_NOT_COLLECTED_NOTE.startswith("作用資訊：")
    assert not templates.EFFECT_NOT_COLLECTED_NOTE_FALLBACK.startswith("作用資訊：")


def test_d18_effect_summaries_have_structured_status_field():
    effect_results = {
        "葉黃素": {"status": "found", "effects": [{"name": "維持視力健康"}]},
        "紅麴": {"status": "not_found", "effects": []},
    }
    summaries = report_agent.build_ingredient_effect_summaries(["葉黃素", "紅麴"], effect_results, [])
    by_ingredient = {s["ingredient"]: s for s in summaries}
    assert by_ingredient["葉黃素"]["effect_status"] == "found"
    assert by_ingredient["紅麴"]["effect_status"] == "not_found"


def test_d19_main_card_aggregates_multiple_not_found_ingredients():
    summaries = [
        {"ingredient": "葉黃素", "effect_display": "維持視力健康", "reminder": "目前未查到相關交互作用紀錄。", "effect_status": "found"},
        {"ingredient": "紅麴", "effect_display": report_agent.EFFECT_NOT_COLLECTED_NOTE, "reminder": "目前未查到相關交互作用紀錄。", "effect_status": "not_found"},
        {"ingredient": "益生菌", "effect_display": report_agent.EFFECT_NOT_COLLECTED_NOTE, "reminder": "目前未查到相關交互作用紀錄。", "effect_status": "not_found"},
    ]
    risk_view = {
        "headline": "測試摘要", "risk_basis": ["測試"], "ingredients_to_watch": ["葉黃素"],
        "recommendation": "如有疑慮請諮詢醫師。", "sources": ["產品資料庫"],
    }
    flex = templates.build_ingredient_risk_flex(risk_view, summaries)
    text = _flex_text(flex)
    assert text.count("目前系統知識庫尚未收錄足夠資料") <= 1
    assert "另有 2 項成分目前尚無作用資料" in text
    assert "紅麴" in text and "益生菌" in text


def test_d20_detail_view_keeps_individual_block_for_real_interaction_note():
    """detail view 聚合時，有真正交互作用提醒的成分必須保留獨立區塊，不能
    因為沒有作用資料就被靜默併入聚合句子、讓使用者漏看安全提醒。
    """
    items = [
        {"ingredient": "魚油", "effect_display": report_agent.EFFECT_NOT_COLLECTED_NOTE, "reminder": "與「紅麴」搭配需留意，也具有抗凝血效果。", "effect_status": "not_found", "interaction_note": "與「紅麴」搭配需留意，也具有抗凝血效果。"},
        {"ingredient": "益生菌", "effect_display": report_agent.EFFECT_NOT_COLLECTED_NOTE, "reminder": "目前未查到相關交互作用紀錄。", "effect_status": "not_found", "interaction_note": "目前未查到相關交互作用紀錄。"},
        {"ingredient": "維生素D", "effect_display": report_agent.EFFECT_NOT_COLLECTED_NOTE, "reminder": "目前未查到相關交互作用紀錄。", "effect_status": "not_found", "interaction_note": "目前未查到相關交互作用紀錄。"},
    ]
    flex = templates.build_ingredient_effects_detail_flex({"product_name": "測試產品", "items": items})
    text = _flex_text(flex)
    assert "抗凝血效果" in text
    assert "另有 2 項成分目前尚無作用資料" in text
    assert "益生菌" in text and "維生素D" in text


def test_d21_effect_card_main_body_does_not_show_raw_url():
    pipeline_result = {
        "original_input": {"text": "葉黃素有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["葉黃素"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "found",
            "query_ingredient": "葉黃素",
            "matched_ingredient_name": "葉黃素",
            "effects": [
                {"name": "維持視力健康", "source_url": "https://example.org/lutein"},
                {"name": "抗氧化作用", "source_url": "https://example.org/lutein"},
                {"name": "保護黃斑部", "source_url": "https://example.org/lutein"},
            ],
            "effect_count": 3,
            "source": "neo4j_ingredient_effect",
        },
    }
    report = report_agent.generate_effect_report(pipeline_result)
    assert "example.org" not in (report.get("source_note_summary") or "")
    assert "3 項作用有 1 筆已標明外部來源" in report["source_note_summary"]
    flex = templates.build_effect_flex(report)
    text = _flex_text(flex)
    assert "https://" not in text
    assert "3 項作用有 1 筆已標明外部來源" in text


def test_d22_compound_question_shows_package_labeled_purpose_not_official_claim():
    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"text": ""},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [
                        {"claim_text": "改善消化不良", "claimed_effect": "改善消化不良", "claim_category": "health_benefit", "certainty_level": "moderate", "possible_red_flags": []}
                    ],
                    "label_information": {"product_name": "強力わかもと", "brand_name": "わかもと製薬"},
                    "entities": {"products": ["強力わかもと"], "brands": ["わかもと製薬"]},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = report_agent.generate_product_query_report(pipeline_result)
    assert report["package_labeled_purpose"] == ["改善消化不良"]
    assert report["package_labeled_purpose_evidence_source"] == "package_observation"
    flex = templates.build_product_query_flex(report)
    text = _flex_text(flex)
    assert "包裝標示用途" in text
    assert "非官方核准功效" in text
    assert "：官方核准功效" not in text
    assert "非官方核准功效" in text


# ---------------------------------------------------------------------------
# E. Regression（測項 23-30）
# ---------------------------------------------------------------------------


def test_e23_existing_supplement_need_phrasing_still_intercepted(monkeypatch):
    """既有 b28 案例（entities.products 完全空）維持攔截。"""
    _push_capture(monkeypatch)
    _patch_retrieval(monkeypatch)
    pipeline_result = _text_pipeline_result_with_entities("已經有吃魚了還需要魚油嗎？", products=[])
    message = main._build_outgoing_message(pipeline_result, "general", "u1")
    assert message[1] == "一般保健諮詢"


def test_e24_new_entity_guard_returns_false_when_no_new_entity(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    merged, pipeline_result = _bundle_and_pipeline_for("這個有什麼功效")
    assert main._question_introduces_new_entity_beyond_bundle(merged, pipeline_result) is False


def test_e25_all_found_summaries_do_not_trigger_aggregation_line():
    summaries = [
        {"ingredient": "葉黃素", "effect_display": "維持視力健康", "reminder": "目前未查到相關交互作用紀錄。", "effect_status": "found"},
    ]
    risk_view = {
        "headline": "測試摘要", "risk_basis": ["測試"], "ingredients_to_watch": ["葉黃素"],
        "recommendation": "如有疑慮請諮詢醫師。", "sources": ["產品資料庫"],
    }
    flex = templates.build_ingredient_risk_flex(risk_view, summaries)
    text = _flex_text(flex)
    assert "另有" not in text


def test_e26_effect_flex_without_source_url_falls_back_to_scope_note():
    pipeline_result = {
        "original_input": {"text": "紅麴有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["紅麴"]}, "label_information": {}, "claims": []},
        "ingredient_effect_retrieval_stage": {
            "status": "found",
            "query_ingredient": "紅麴",
            "matched_ingredient_name": "紅麴",
            "effects": [{"name": "調節血脂"}],
            "effect_count": 1,
            "source": "neo4j_ingredient_effect",
        },
    }
    report = report_agent.generate_effect_report(pipeline_result)
    assert report["source_note_summary"] is None
    flex = templates.build_effect_flex(report)
    text = _flex_text(flex)
    assert "https://" not in text and "http://" not in text


def test_e27_product_query_without_claims_has_no_package_purpose_line():
    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "威望身寶寧有健康食品許可嗎？"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": "威望身寶寧", "brand_name": None},
                    "entities": {"products": ["威望身寶寧"], "brands": []},
                }
            }
        },
        "product_retrieval_stage": {
            "status": "found", "source": "neo4j_product",
            "product": {"product_name": "威望身寶寧", "brand_name": None, "ingredients": ["DHA"]},
            "attempted_sources": ["neo4j_product"],
        },
    }
    report = report_agent.generate_product_query_report(pipeline_result)
    assert report["package_labeled_purpose"] == []
    flex = templates.build_product_query_flex(report)
    text = _flex_text(flex)
    assert "包裝標示用途" not in text


def test_e28_risk_regulatory_scope_defaults_safely_without_bundle_stage():
    """非多圖流程（沒有 multimodal_bundle_stage 這個 key）也不得炸掉，必須
    安全預設為 taiwan_food。"""
    pipeline_result = {"original_input": {"text": "測試"}}
    scope = report_agent._determine_risk_regulatory_scope(pipeline_result)
    assert scope == "taiwan_food"


def test_e29_ordinary_sentence_is_not_misrecognized_as_contextual_product_question(monkeypatch):
    _fake_question_semantic_extraction(monkeypatch)
    merged, pipeline_result = _bundle_and_pipeline_for("請問可以跟維他命一起吃嗎")
    assert main._is_contextual_product_level_question(
        merged["question_text"], merged, pipeline_result
    ) is False


def test_e30_case_f_registered_product_verification_unaffected(monkeypatch):
    """CASE F 迴歸：「威望身寶寧有健康食品許可嗎？」（具體品名，資料庫查
    找到單一相符紀錄）必須維持正常運作，不受本輪泛用成分防護影響。
    """
    _push_capture(monkeypatch)

    def _fake_found(brand_name=None, product_name=None):
        return {
            "status": "found", "source": "neo4j_product",
            "product": {"product_name": "威望身寶寧", "brand_name": None, "ingredients": ["DHA"], "license_no": "衛署健食字第A00001號"},
            "candidates": [{"product_name": "威望身寶寧"}],
            "query": {"brand_name": brand_name, "product_name": product_name},
            "attempted_sources": ["neo4j_product"],
        }

    _patch_retrieval(monkeypatch, product_fn=_fake_found)
    pipeline_result = _text_pipeline_result_with_entities(
        "威望身寶寧有健康食品許可嗎？", product_name="威望身寶寧", products=["威望身寶寧"]
    )
    pipeline_result["product_retrieval_stage"] = _fake_found(product_name="威望身寶寧")
    message = main._build_outgoing_message(pipeline_result, "health_food_query", "u1")
    text = _flex_text(message[2])
    assert "威望身寶寧" in text
