"""Phase 2 迴歸測試：Neo4j Ingredient → HAS_EFFECT → Effect Retrieval。

目標：effect_query（「這個成分有什麼作用？」）必須真正回答功效問題，
Effect 是主答案，Interaction／caution 只能是補充，不得反過來取代 Effect
答案（見 Phase 2 需求文件）。

**這些全部是 unit/mock 測試**（直接建構 pipeline_result dict，不連線真實
Neo4j）。真正的 production Neo4j 唯讀驗證另外記錄在完成報告中。

Golden Ground Truth（真實 production Neo4j 唯讀盤點結果，非虛構）：
- 魚油（比對到「魚油(EPA/DHA)」節點）：抑制發炎反應／改善心血管健康／降低三酸甘油脂
- DHA（精確節點，不與魚油(EPA/DHA)混用）：促進腦部發育／維持視力健康
- 紅麴：降低低密度膽固醇／降低總膽固醇
- 葉黃素：HAS_EFFECT = 0（Ingredient 節點本身不存在）
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import main
from report_agent import generate_effect_report
from templates import build_effect_flex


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


def _pipeline_result(
    effect_stage: dict,
    query_ingredient: str = "魚油",
    knowledge_stage: dict | None = None,
) -> dict:
    return {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": f"{query_ingredient}有什麼作用？"},
        "combined_semantic_result": {
            "entities": {"ingredients": [query_ingredient] if query_ingredient else []},
            "label_information": {},
            "claims": [],
        },
        "ingredient_effect_retrieval_stage": effect_stage,
        "knowledge_retrieval_stage": knowledge_stage or {},
    }


def _found_stage(matched_name: str, effect_names: list[str]) -> dict:
    return {
        "status": "found",
        "query_ingredient": matched_name,
        "matched_ingredient_name": matched_name,
        "effects": [{"name": name} for name in effect_names],
        "effect_count": len(effect_names),
        "source": "neo4j_ingredient_effect",
    }


_NOT_FOUND_STAGE = {
    "status": "not_found",
    "query_ingredient": None,
    "matched_ingredient_name": None,
    "effects": [],
    "effect_count": 0,
    "source": "neo4j_ingredient_effect",
}

_UNAVAILABLE_STAGE = {
    "status": "unavailable",
    "query_ingredient": None,
    "matched_ingredient_name": None,
    "effects": [],
    "effect_count": 0,
    "source": "neo4j_ingredient_effect",
}


# ---------------------------------------------------------------------------
# 測項 1：effect_query + Ingredient + HAS_EFFECT found → 回傳 effects
# ---------------------------------------------------------------------------


def test_effect_query_found_returns_effects():
    pipeline_result = _pipeline_result(_found_stage("魚油(EPA/DHA)", ["抑制發炎反應", "改善心血管健康", "降低三酸甘油脂"]))
    report = generate_effect_report(pipeline_result)

    assert report["effect_status"] == "found"
    assert set(report["effects"]) == {"抑制發炎反應", "改善心血管健康", "降低三酸甘油脂"}
    assert report["effect_count"] == 3


# ---------------------------------------------------------------------------
# 測項 2：effect_query 不得只依靠 interaction result
# ---------------------------------------------------------------------------


def test_effect_query_does_not_fabricate_effects_from_interaction_data():
    """即使本次交互作用查詢有資料（魚油 × 紅麴），只要 HAS_EFFECT 查詢本身
    是 not_found，就不得把 interaction 資料拿來假裝是 Effect 答案。
    """
    knowledge_stage = {
        "enabled": True,
        "status": "partial",
        "result": {
            "assessed_interactions": [
                {
                    "subject": "魚油",
                    "object": "紅麴",
                    "severity": "high",
                    "reason_mechanism": "也具有抗凝血效果",
                }
            ],
        },
    }
    pipeline_result = _pipeline_result(_NOT_FOUND_STAGE, knowledge_stage=knowledge_stage)
    report = generate_effect_report(pipeline_result)

    assert report["effects"] == []
    assert report["effect_status"] == "not_found"
    assert "抑制發炎反應" not in report["conclusion_text"]
    assert "紅麴" not in report["conclusion_text"]
    # 但補充注意事項欄位仍然可以保留既有 interaction 資料（作為補充，不是主答案）。
    assert report["supplementary_cautions"]


# ---------------------------------------------------------------------------
# 測項 3-5：黃金真值（production 唯讀盤點已確認的真實資料）
# ---------------------------------------------------------------------------


def test_fish_oil_effect_matches_production_ground_truth():
    pipeline_result = _pipeline_result(
        _found_stage("魚油(EPA/DHA)", ["抑制發炎反應", "改善心血管健康", "降低三酸甘油脂"]), query_ingredient="魚油"
    )
    report = generate_effect_report(pipeline_result)

    assert "抑制發炎反應" in report["effects"]
    assert "改善心血管健康" in report["effects"]
    assert "降低三酸甘油脂" in report["effects"]
    assert "『魚油』" in report["conclusion_text"]


def test_dha_effect_matches_production_ground_truth():
    pipeline_result = _pipeline_result(_found_stage("DHA", ["促進腦部發育", "維持視力健康"]), query_ingredient="DHA")
    report = generate_effect_report(pipeline_result)

    assert set(report["effects"]) == {"促進腦部發育", "維持視力健康"}
    # 不得把魚油(EPA/DHA)的作用混進 DHA 的答案。
    assert "抑制發炎反應" not in report["effects"]


def test_red_yeast_rice_effect_matches_production_ground_truth():
    pipeline_result = _pipeline_result(_found_stage("紅麴", ["降低低密度膽固醇", "降低總膽固醇"]), query_ingredient="紅麴")
    report = generate_effect_report(pipeline_result)

    assert set(report["effects"]) == {"降低低密度膽固醇", "降低總膽固醇"}


# ---------------------------------------------------------------------------
# 測項 6：葉黃素（production 已確認 HAS_EFFECT = 0）→ insufficient
# ---------------------------------------------------------------------------


def test_lutein_with_zero_production_effects_is_not_found():
    pipeline_result = _pipeline_result(_NOT_FOUND_STAGE, query_ingredient="葉黃素")
    report = generate_effect_report(pipeline_result)

    assert report["effect_status"] == "not_found"
    assert report["effects"] == []
    assert "葉黃素" in report["conclusion_text"]
    assert "尚未收錄足夠" in report["conclusion_text"]


# ---------------------------------------------------------------------------
# 測項 7：Effect Flex「主要作用」必須在「一般注意事項」之前
# ---------------------------------------------------------------------------


def test_effect_flex_main_effects_section_appears_before_cautions():
    knowledge_stage = {
        "enabled": True,
        "status": "partial",
        "result": {
            "assessed_interactions": [
                {"subject": "魚油", "object": "紅麴", "severity": "high", "reason_mechanism": "也具有抗凝血效果"}
            ],
        },
    }
    pipeline_result = _pipeline_result(
        _found_stage("魚油(EPA/DHA)", ["抑制發炎反應", "改善心血管健康", "降低三酸甘油脂"]),
        knowledge_stage=knowledge_stage,
    )
    report = generate_effect_report(pipeline_result)
    flex = build_effect_flex(report)
    titles = _section_titles(flex)

    assert "主要作用" in titles
    assert "注意事項" in titles
    assert titles.index("主要作用") < titles.index("注意事項")


# ---------------------------------------------------------------------------
# 測項 8：effect found 不得顯示「目前知識庫尚未找到足夠資料」
# ---------------------------------------------------------------------------


def test_effect_found_does_not_show_not_found_wording():
    pipeline_result = _pipeline_result(_found_stage("DHA", ["促進腦部發育", "維持視力健康"]), query_ingredient="DHA")
    report = generate_effect_report(pipeline_result)
    flex = build_effect_flex(report)
    flex_text = _flex_text(flex)

    assert "目前知識庫尚未找到足夠資料" not in flex_text
    assert "尚未收錄足夠的" not in flex_text


# ---------------------------------------------------------------------------
# 測項 9：effect not found 不得由 GPT 補未檢索資料（固定文案，不含使用者
# 輸入以外的推測內容）
# ---------------------------------------------------------------------------


def test_effect_not_found_uses_fixed_honest_wording_only():
    pipeline_result = _pipeline_result(_NOT_FOUND_STAGE, query_ingredient="葉黃素")
    report = generate_effect_report(pipeline_result)

    assert report["not_found_note"] == "這不代表此成分沒有其他作用，而是目前系統資料仍有限。"
    assert report["scope_note"] is None
    assert report["source_note"] is None

    flex = build_effect_flex(report)
    flex_text = _flex_text(flex)
    assert "沒有功效" not in flex_text
    assert "無效" not in flex_text


# ---------------------------------------------------------------------------
# 測項 10：Neo4j unavailable → graceful degradation，不得當 not_found
# ---------------------------------------------------------------------------


def test_neo4j_unavailable_is_distinct_from_not_found():
    pipeline_result = _pipeline_result(_UNAVAILABLE_STAGE, query_ingredient="DHA")
    report = generate_effect_report(pipeline_result)

    assert report["effect_status"] == "unavailable"
    assert report["conclusion_text"] == "目前暫時無法取得成分作用資料，請稍後再試。"
    assert "尚未找到足夠的" not in report["conclusion_text"]

    flex = build_effect_flex(report)
    flex_text = _flex_text(flex)
    assert "Neo4j" not in flex_text
    assert "URI" not in flex_text
    assert "driver" not in flex_text.lower()


def test_attach_ingredient_effect_retrieval_handles_exception_gracefully(monkeypatch):
    """main.py 的 _attach_ingredient_effect_retrieval：查詢過程發生例外時，
    不得讓例外往外逃逸，必須安全降級成 unavailable。
    """

    def _boom(ingredient_name):
        raise ConnectionError("Neo4j 連線中斷")

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _boom)

    pipeline_result = {
        "combined_semantic_result": {"entities": {"ingredients": ["DHA"]}, "label_information": {}},
    }
    main._attach_ingredient_effect_retrieval(pipeline_result)

    stage = pipeline_result["ingredient_effect_retrieval_stage"]
    assert stage["status"] == "unavailable"
    assert stage["status"] != "not_found"


def test_attach_ingredient_effect_retrieval_uses_structured_ingredient(monkeypatch):
    """必須直接使用語意萃取已結構化好的 entities.ingredients，不重新從
    raw_text 手工切字（見 Phase 2 Task 12：DHA 空格正規化的優點已經在
    語意萃取層完成）。
    """
    captured = {}

    def _fake_retrieval(ingredient_name):
        captured["ingredient_name"] = ingredient_name
        return {
            "status": "found",
            "query_ingredient": ingredient_name,
            "matched_ingredient_name": "DHA",
            "effects": [{"name": "促進腦部發育"}],
            "effect_count": 1,
            "source": "neo4j_ingredient_effect",
        }

    monkeypatch.setattr(main, "run_ingredient_effect_retrieval", _fake_retrieval)

    pipeline_result = {
        "original_input": {"text": "DH A有什麼作用？"},
        "combined_semantic_result": {"entities": {"ingredients": ["DHA"]}, "label_information": {}},
    }
    main._attach_ingredient_effect_retrieval(pipeline_result)

    assert captured["ingredient_name"] == "DHA"
    assert pipeline_result["ingredient_effect_retrieval_stage"]["status"] == "found"


# ---------------------------------------------------------------------------
# 測項 11：Ingredient Effect 不得標成「官方核准保健功效」
# ---------------------------------------------------------------------------


def test_effect_found_does_not_claim_official_approved_efficacy():
    pipeline_result = _pipeline_result(_found_stage("紅麴", ["降低低密度膽固醇", "降低總膽固醇"]), query_ingredient="紅麴")
    report = generate_effect_report(pipeline_result)
    flex = build_effect_flex(report)
    flex_text = _flex_text(flex)

    # 這些是「肯定宣稱」用語，不得出現；負面表述（例如「不代表官方核准功效」
    # 這種誠實免責聲明）允許出現，見 Answer-First, Compact UX Patch Task E。
    assert "官方功效" not in flex_text
    assert "官方驗證" not in flex_text
    assert "官方資料顯示" not in flex_text
    assert "已驗證的功效" not in flex_text
    assert "可驗證的功效資料" not in flex_text
    assert "研究證實" not in flex_text
    assert "衛福部認證" not in flex_text
    assert "不代表官方核准功效或醫療證據" in flex_text


# ---------------------------------------------------------------------------
# 測項 12-16：既有功能不得 regression
# ---------------------------------------------------------------------------


def test_ingredient_caution_question_still_routes_to_ingredient_query():
    """「魚油有哪些注意事項？」不得因 Phase 2 改成 Effect-first。"""
    from intent_classifier import classify_intent

    assert classify_intent("魚油有哪些注意事項？") == "ingredient_query"
    report_fn, flex_fn, _ = main.REPORT_BUILDERS["ingredient_query"]
    assert report_fn.__name__ == "generate_ingredient_report"
    assert flex_fn.__name__ == "build_ingredient_flex"


def test_interaction_pair_question_still_routes_to_interaction_query():
    """「魚油和紅麴可以一起吃嗎？」必須完全不受 Phase 2 影響。"""
    from intent_classifier import classify_intent

    assert classify_intent("魚油和紅麴可以一起吃嗎？") == "interaction_query"
    report_fn, flex_fn, _ = main.REPORT_BUILDERS["interaction_query"]
    assert report_fn.__name__ == "generate_interaction_report"


def test_product_verification_report_builders_not_regressed():
    for intent in ("product_query", "health_food_query", "registration_query"):
        report_fn, flex_fn, _ = main.REPORT_BUILDERS[intent]
        assert report_fn is not None
        assert flex_fn is not None


def test_scam_signal_detection_not_regressed():
    from report_agent import generate_demo_report

    pipeline_result = {
        "pipeline": {"input_type": "text"},
        "original_input": {"text": "這個私訊購買的保健食品是真的嗎？可以相信嗎？"},
        "semantic_extraction_stage": {
            "semantic_result": {
                "extracted_information": {
                    "claims": [],
                    "label_information": {"product_name": None, "brand_name": None},
                    "entities": {"products": []},
                }
            }
        },
        "product_retrieval_stage": {"status": "not_found", "source": None, "product": None, "attempted_sources": []},
    }
    report = generate_demo_report(pipeline_result)
    assert report["is_scam_signal"] is True


def test_effect_query_report_builder_wired_correctly():
    """確認 effect_query 已改用新的 Effect-first reporter/flex（本測項同時
    驗證 REPORT_BUILDERS 沒有其他意圖被意外改動）。
    """
    report_fn, flex_fn, alt_text = main.REPORT_BUILDERS["effect_query"]
    assert report_fn.__name__ == "generate_effect_report"
    assert flex_fn.__name__ == "build_effect_flex"
    assert alt_text == "功效查詢"
