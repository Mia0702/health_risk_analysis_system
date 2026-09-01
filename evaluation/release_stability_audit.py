"""Final Release Stabilization Task H — Automated Production Release Audit。

唯讀 script，不寫入 Neo4j／Supabase 任何資料，也不修改
tfda_registry_sync.py／tfda_merge_v3/。目的是把過去只能靠人工在真實 LINE
一個一個按才會發現的資料品質／routing／evidence 問題，改成一次性、
deterministic、可重複執行的稽核，一次產出：

    evaluation/results/release_stability_latest.md
    evaluation/results/release_stability_latest.json

涵蓋範圍（見 Final Release Stabilization ticket Section 28-33）：
    29. Product Registry Audit（讀 production Neo4j，全量、不抽樣）
    30. Retrieval Structural Audit（名稱唯一性／別名碰撞／字號重複／
        normalized-name collision，純 deterministic，不呼叫 GPT）
    31. Ingredient Coverage Audit（release fixture 成分的 KG／HAS_EFFECT／
        CONFLICTS_WITH 涵蓋率）
    32. Interaction Coverage Audit（已知配對 pair-order-independent 驗證）
    33. Usage Parser Audit（serving／recommended／maximum／frequency／
        conflict 分類 fixture）
    34. Conversation Audit（Non-actionable Conversation Guard fixture）
    35. Package Claim Audit（sanitize_package_claims_for_risk() fixture）

Neo4j 本次無法連線時，第 29-32 節安全降級為 "unavailable"（不得假裝有
資料），第 33-35 節本身是純 deterministic function 呼叫，不依賴任何外部
連線，永遠會執行。

用法：
    python evaluation/release_stability_audit.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
LINE_DEMO_APP_DIR = REPO_ROOT / "line_demo_app"
RESULTS_DIR = EVAL_DIR / "results"

# 注意：knowledge_retrieval/ 底下的 __init__.py 鏈（knowledge_retrieval →
# knowledge_retrieval.src → knowledge_retrieval_service.py）本身用
# `from config.settings import OUTPUT_DIR` 這種 bare import，需要
# knowledge_retrieval/ 自己在 sys.path 最前面；但 import main 之後，
# researcher_agent.py 內部動態載入 research_pipeline_service.py 也需要
# 同一個 bare `config` 名稱指向 research_pipeline/ 自己的 config——兩者
# 互相排斥，不能同時把 knowledge_retrieval/ 與 research_pipeline/ 都放在
# sys.path 上讓 bare `config` import 生效。
#
# 這裡採用跟 researcher_agent.py::_load_research_pipeline_service() 同一種
# 手法：用 importlib.util.spec_from_file_location() 直接從檔案路徑載入
# neo4j_adapter.py 本身（該檔案只 import neo4j／difflib／os／re，完全沒有
# 任何 relative／bare package import），繞過整條 __init__.py 鏈，避免任何
# 模組撞名，也不需要把 knowledge_retrieval/ 加進 sys.path。
sys.path.insert(0, str(LINE_DEMO_APP_DIR))

try:
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except Exception:
    pass


def _load_neo4j_adapter_class():
    adapter_path = REPO_ROOT / "knowledge_retrieval" / "src" / "adapters" / "neo4j_adapter.py"
    try:
        spec = importlib.util.spec_from_file_location("_release_audit_neo4j_adapter", adapter_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.Neo4jAdapter
    except Exception:
        return None


Neo4jAdapter = _load_neo4j_adapter_class()
_NEO4J_IMPORT_OK = Neo4jAdapter is not None

import main as line_main  # noqa: E402
import multimodal_merge  # noqa: E402
import report_agent  # noqa: E402
import pending_multimodal_bundle as pmb  # noqa: E402


def _get_neo4j_adapter():
    """唯讀連線取得——連線失敗或本身不可用一律回傳 None，呼叫端必須明確
    區分「沒有資料」與「本次無法連線查證」，不得混為一談（見 Section 9：
    網路失敗 != no record，這裡的稽核腳本同樣適用這個原則）。
    """
    if not _NEO4J_IMPORT_OK:
        return None
    try:
        adapter = Neo4jAdapter()
    except Exception:
        return None
    return adapter if getattr(adapter, "available", False) else None


def _normalize_identity(value) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = re.sub(r"[®™©·・、，,。.\-_/\\|()（）\[\]【】\"'　\s]+", "", text)
    return text.strip().lower()


# ---------------------------------------------------------------------------
# Section 29：Product Registry Audit
# ---------------------------------------------------------------------------

_HISTORICAL_STATUS_SUFFIX_KEYWORDS = ["本證失效", "註銷", "廢止", "撤銷", "失效"]


def audit_product_registry(adapter) -> dict:
    if adapter is None:
        return {
            "status": "unavailable",
            "message": "Neo4j 本次無法連線，略過 Product Registry 現行資料稽核（不代表資料庫本身沒有資料）。",
        }
    with adapter.driver.session() as session:
        product_total = session.run("MATCH (p:Product) RETURN count(p) AS c").single()["c"]
        supplement_total = session.run("MATCH (p:SupplementProduct) RETURN count(p) AS c").single()["c"]

        status_conflict_rows = [
            dict(r)
            for r in session.run(
                "MATCH (p:Product) WHERE p.status_conflict_flag = true "
                "RETURN p.name AS name, p.license_no AS license_no, p.status AS status, "
                "p.status_suffix_raw AS status_suffix_raw ORDER BY p.name"
            )
        ]
        status_suffix_rows = [
            dict(r)
            for r in session.run(
                "MATCH (p:Product) WHERE p.status_suffix_raw IS NOT NULL AND p.status_suffix_raw <> '' "
                "RETURN p.name AS name, p.license_no AS license_no, p.status AS status, "
                "p.status_suffix_raw AS status_suffix_raw, p.status_conflict_flag AS status_conflict_flag "
                "ORDER BY p.name"
            )
        ]
        missing_record_type_product = session.run(
            "MATCH (p:Product) WHERE p.record_type IS NULL RETURN count(p) AS c"
        ).single()["c"]
        missing_record_type_supplement = session.run(
            "MATCH (p:SupplementProduct) WHERE p.record_type IS NULL RETURN count(p) AS c"
        ).single()["c"]
        missing_official_source_url = session.run(
            "MATCH (p:Product) WHERE p.official_product_url IS NULL AND p.url IS NULL RETURN count(p) AS c"
        ).single()["c"]
        alias_bearing_product = session.run(
            "MATCH (p:Product) WHERE p.name_aliases IS NOT NULL RETURN count(p) AS c"
        ).single()["c"]
        alias_bearing_supplement = session.run(
            "MATCH (p:SupplementProduct) WHERE p.name_aliases IS NOT NULL RETURN count(p) AS c"
        ).single()["c"]

    historical_rows = [
        row
        for row in status_suffix_rows
        if not row.get("status_conflict_flag")
        and any(keyword in (row.get("status_suffix_raw") or "") for keyword in _HISTORICAL_STATUS_SUFFIX_KEYWORDS)
    ]
    current_looking_count = product_total - len(status_conflict_rows) - len(historical_rows)

    return {
        "status": "ok",
        "product_total": product_total,
        "supplement_total": supplement_total,
        "current_looking_count": current_looking_count,
        "status_conflict_count": len(status_conflict_rows),
        "status_conflict_records": status_conflict_rows,
        "status_suffix_non_empty_count": len(status_suffix_rows),
        "status_suffix_records": status_suffix_rows,
        "historical_or_inactive_count": len(historical_rows),
        "historical_or_inactive_records": historical_rows,
        "missing_record_type_product": missing_record_type_product,
        "missing_record_type_supplement": missing_record_type_supplement,
        "missing_official_source_url_product": missing_official_source_url,
        "alias_bearing_product_count": alias_bearing_product,
        "alias_bearing_supplement_count": alias_bearing_supplement,
    }


# ---------------------------------------------------------------------------
# Section 30：Retrieval Structural Audit
# ---------------------------------------------------------------------------


def audit_retrieval_structure(adapter) -> dict:
    if adapter is None:
        return {"status": "unavailable", "message": "Neo4j 本次無法連線，略過 Retrieval Structural Audit。"}

    with adapter.driver.session() as session:
        product_names = [r["name"] for r in session.run("MATCH (p:Product) RETURN p.name AS name") if r["name"]]
        supplement_names = [
            r["name_zh"]
            for r in session.run("MATCH (p:SupplementProduct) RETURN p.name_zh AS name_zh")
            if r["name_zh"]
        ]
        license_rows = [
            dict(r)
            for r in session.run(
                "MATCH (p) WHERE (p:Product OR p:SupplementProduct) AND p.license_no IS NOT NULL "
                "RETURN p.license_no AS license_no, labels(p) AS node_labels"
            )
        ]

    product_name_counts = Counter(product_names)
    supplement_name_counts = Counter(supplement_names)
    license_counts = Counter(str(row["license_no"]) for row in license_rows)

    normalized_product_counts = Counter(_normalize_identity(name) for name in product_names)
    normalized_supplement_counts = Counter(_normalize_identity(name) for name in supplement_names)

    return {
        "status": "ok",
        "product_exact_name_unique": len(product_name_counts) == len(product_names),
        "product_exact_name_duplicates": {k: v for k, v in product_name_counts.items() if v > 1},
        "supplement_exact_name_unique": len(supplement_name_counts) == len(supplement_names),
        "supplement_exact_name_duplicates": {k: v for k, v in supplement_name_counts.items() if v > 1},
        "license_no_duplicates": {k: v for k, v in license_counts.items() if v > 1},
        "product_normalized_name_collisions": {
            k: v for k, v in normalized_product_counts.items() if v > 1 and k
        },
        "supplement_normalized_name_collisions": {
            k: v for k, v in normalized_supplement_counts.items() if v > 1 and k
        },
    }


# ---------------------------------------------------------------------------
# Section 31：Ingredient Coverage Audit
# ---------------------------------------------------------------------------

# Release fixture／既有測試包裝常見的 canonical active ingredients，涵蓋
# R1／RA-1／本輪驗收案例實際用過的成分名稱，不是任何特定產品專屬清單。
_RELEASE_FIXTURE_INGREDIENTS = [
    "魚油", "紅麴", "DHA", "EPA", "維生素E", "維生素D", "維生素C",
    "葉黃素", "鐵", "鎂", "鈣", "益生菌", "膠原蛋白", "葡萄糖胺",
    "維生素B1", "維生素B2", "維生素B6", "維生素B12", "菸鹼醯胺", "生物素", "葉酸",
    "葡萄糖酸亞鐵", "氧化鎂", "本多酸鈣", "芝麻素",
]


def audit_ingredient_coverage(adapter) -> dict:
    if adapter is None:
        return {"status": "unavailable", "message": "Neo4j 本次無法連線，略過 Ingredient Coverage Audit。"}

    rows = []
    with adapter.driver.session() as session:
        for name in _RELEASE_FIXTURE_INGREDIENTS:
            node_exists = session.run(
                "MATCH (i:Ingredient {name: $name}) RETURN count(i) AS c", name=name
            ).single()["c"]
            has_effect_count = session.run(
                "MATCH (i:Ingredient {name: $name})-[:HAS_EFFECT]->(e:Effect) RETURN count(e) AS c", name=name
            ).single()["c"]
            conflicts_with_count = session.run(
                "MATCH (i:Ingredient {name: $name})-[:CONFLICTS_WITH]->(x) RETURN count(x) AS c", name=name
            ).single()["c"]
            canonical_alias_used = name in main_ingredient_effect_lookup_canonical_map()
            rows.append(
                {
                    "ingredient": name,
                    "kg_node_found": bool(node_exists),
                    "has_effect_count": has_effect_count,
                    "conflicts_with_count": conflicts_with_count,
                    "canonical_alias_used": canonical_alias_used,
                }
            )

    total_checked = len(rows)
    has_effect_covered = sum(1 for row in rows if row["has_effect_count"] > 0)
    return {
        "status": "ok",
        "rows": rows,
        "total_checked": total_checked,
        "has_effect_covered": has_effect_covered,
        "has_effect_coverage_ratio": round(has_effect_covered / total_checked, 3) if total_checked else 0.0,
    }


def main_ingredient_effect_lookup_canonical_map() -> dict:
    return dict(getattr(line_main, "_INGREDIENT_EFFECT_LOOKUP_FORM_CANONICAL_MAP", {}))


# ---------------------------------------------------------------------------
# Section 32：Interaction Coverage Audit
# ---------------------------------------------------------------------------

_KNOWN_INTERACTION_PAIRS = [
    ("魚油", "紅麴"),
]


def _run_interaction_query(subjects: list[str], objects: list[str]) -> dict:
    combined_semantic_result = {
        "label_information": {"active_or_key_ingredients": subjects},
        "entities": {"ingredients": subjects, "products": [], "brands": [], "supplements": list(objects)},
        "claims": [],
        "evidence_mentions": [],
        "raw_content": {"text": f"{'/'.join(subjects)}可以跟{'/'.join(objects)}一起吃嗎"},
    }
    try:
        result = line_main.run_knowledge_retrieval(semantic_input=combined_semantic_result, save_outputs=False)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    return {
        "status": "ok",
        "assessed_interactions": result.get("assessed_interactions") or [],
        "interaction_context_status": result.get("interaction_context_status"),
    }


def audit_interaction_coverage() -> dict:
    """不修改 interaction_checker.py／CONFLICTS_WITH 原始資料，只呼叫既有
    run_knowledge_retrieval() 做 pair-order-independent 驗證，純粹讀取既有
    行為，不寫入任何資料。"""
    pair_results = []
    for subject, obj in _KNOWN_INTERACTION_PAIRS:
        forward = _run_interaction_query([subject], [obj])
        backward = _run_interaction_query([obj], [subject])
        forward_count = len(forward.get("assessed_interactions") or [])
        backward_count = len(backward.get("assessed_interactions") or [])
        pair_results.append(
            {
                "pair": f"{subject} x {obj}",
                "forward_assessed_count": forward_count,
                "backward_assessed_count": backward_count,
                "order_independent": forward_count == backward_count and forward_count >= 1,
                "forward_status": forward.get("status"),
                "backward_status": backward.get("status"),
            }
        )
    return {"status": "ok", "known_pairs": pair_results}


# ---------------------------------------------------------------------------
# Section 33：Usage Parser Audit
# ---------------------------------------------------------------------------


def _merge_single_usage_text(text: str) -> dict:
    return multimodal_merge._merge_usage_evidence([{"source_index": 0, "text": text}])


def _merge_two_usage_texts(text_a: str, text_b: str) -> dict:
    return multimodal_merge._merge_usage_evidence(
        [{"source_index": 0, "text": text_a}, {"source_index": 1, "text": text_b}]
    )


def audit_usage_parser() -> dict:
    cases = []

    def _record(label, result, expect):
        cases.append(
            {
                "case": label,
                "usage": result.get("usage"),
                "usage_conflict": result.get("usage_conflict"),
                "serving_size_text": result.get("serving_size_text"),
                "maximum_limit_text": result.get("maximum_limit_text"),
                "has_recommended_dosage": result.get("has_recommended_dosage"),
                "expected": expect,
            }
        )

    _record("A: 每日2顆", _merge_single_usage_text("每日2顆"), "recommended_dosage, no conflict")
    _record("B: 每次1錠，每日2次", _merge_single_usage_text("每次1錠，每日2次"), "recommended_dosage + frequency")
    _record("C: 每一份量4顆", _merge_single_usage_text("每一份量4顆"), "serving_size only")
    _record("D: 一日請勿超過4顆", _merge_single_usage_text("一日請勿超過4顆"), "maximum_limit only")
    _record(
        "E: 每份量4顆 + 一日請勿超過4顆",
        _merge_single_usage_text("每一份量4顆，一日請勿超過4顆"),
        "serving_size + maximum_limit, NOT a conflict",
    )
    _record(
        "F: 每日建議2顆 + 一日請勿超過4顆",
        _merge_single_usage_text("每日建議2顆，一日請勿超過4顆"),
        "recommended_dosage + maximum_limit, NOT a conflict",
    )
    _record(
        "G: photo1 usage None + photo2 usage present",
        _merge_two_usage_texts("", "每日2顆"),
        "missing + evidence -> use evidence, NOT a conflict",
    )

    all_pass = all(
        not (c["case"].startswith(("E:", "F:", "G:")) and c["usage_conflict"]) for c in cases
    )
    return {"status": "ok", "cases": cases, "all_expected_non_conflicts_hold": all_pass}


# ---------------------------------------------------------------------------
# Section 34：Conversation Audit
# ---------------------------------------------------------------------------

_NON_ACTIONABLE_FIXTURES = ["哈囉", "你在幹嘛", "你是誰", "謝謝", "好的", "嗯", "傳錯了", "算了", "幫我寫Python"]
_MUST_NOT_INTERCEPT_FIXTURES = ["威望身寶寧", "魚油有什麼作用", "可以跟紅麴一起吃嗎"]


def audit_conversation_guard() -> dict:
    non_actionable_results = []
    for text in _NON_ACTIONABLE_FIXTURES:
        kind = line_main._classify_non_actionable_conversation(text)
        is_out_of_scope = line_main._is_out_of_scope_request(text)
        intercepted = bool(kind) or is_out_of_scope
        non_actionable_results.append(
            {"text": text, "classified_kind": kind, "is_out_of_scope": is_out_of_scope, "intercepted": intercepted}
        )

    must_not_intercept_results = []
    for text in _MUST_NOT_INTERCEPT_FIXTURES:
        kind = line_main._classify_non_actionable_conversation(text)
        is_out_of_scope = line_main._is_out_of_scope_request(text)
        intercepted = bool(kind) or is_out_of_scope
        must_not_intercept_results.append(
            {"text": text, "classified_kind": kind, "is_out_of_scope": is_out_of_scope, "wrongly_intercepted": intercepted}
        )

    all_non_actionable_intercepted = all(r["intercepted"] for r in non_actionable_results)
    no_false_positives = all(not r["wrongly_intercepted"] for r in must_not_intercept_results)

    return {
        "status": "ok",
        "non_actionable_fixtures": non_actionable_results,
        "must_not_intercept_fixtures": must_not_intercept_results,
        "all_non_actionable_intercepted": all_non_actionable_intercepted,
        "no_false_positives_on_real_questions": no_false_positives,
    }


# ---------------------------------------------------------------------------
# Section 35：Package Claim Audit
# ---------------------------------------------------------------------------

_PACKAGE_CLAIM_FIXTURES = [
    {"text": "每日2顆", "field": "usage", "expected_is_claim": False},
    {"text": "服藥者請詢問醫師", "field": "warnings", "expected_is_claim": False},
    {"text": "置於陰涼處", "field": "storage", "expected_is_claim": False},
    {"text": "已投保產品責任險", "field": "insurance", "expected_is_claim": False},
    {"text": "促進代謝", "field": "marketing", "expected_is_claim": True},
    {"text": "治療失眠", "field": "marketing", "expected_is_claim": True},
]


def audit_package_claims() -> dict:
    results = []
    for fixture in _PACKAGE_CLAIM_FIXTURES:
        text = fixture["text"]
        field = fixture["field"]
        # usage／warnings 兩種 field 有對應的 label_information 欄位可以
        # 比對重疊；storage／insurance／marketing 沒有對應欄位，只靠
        # sanitize_package_claims_for_risk() 內建的關鍵字規則判斷，這裡用
        # 空 label_info 呼叫才是正確的測試情境（不是「兩種都測、任一存活
        # 就算 claim」這種會互相污染判斷的邏輯）。
        if field == "usage":
            label_info = {"usage": text, "warnings": []}
        elif field == "warnings":
            label_info = {"usage": "", "warnings": [text]}
        else:
            label_info = {"usage": "", "warnings": []}
        claims = [{"claim_text": text}]
        sanitized = report_agent.sanitize_package_claims_for_risk(claims, label_info)
        is_claim = bool(sanitized)
        results.append(
            {
                "text": text,
                "field": fixture["field"],
                "expected_is_claim": fixture["expected_is_claim"],
                "actual_is_claim": is_claim,
                "matches_expectation": is_claim == fixture["expected_is_claim"],
            }
        )
    all_match = all(r["matches_expectation"] for r in results)
    return {"status": "ok", "cases": results, "all_expectations_met": all_match}


# ---------------------------------------------------------------------------
# 彙整與輸出
# ---------------------------------------------------------------------------


def run_full_audit() -> dict:
    adapter = _get_neo4j_adapter()
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "neo4j_connected": adapter is not None,
        "product_registry": audit_product_registry(adapter),
        "retrieval_structure": audit_retrieval_structure(adapter),
        "ingredient_coverage": audit_ingredient_coverage(adapter),
        "interaction_coverage": audit_interaction_coverage(),
        "usage_parser": audit_usage_parser(),
        "conversation_guard": audit_conversation_guard(),
        "package_claims": audit_package_claims(),
    }
    return report


def _fmt_count(value) -> str:
    return str(value) if value is not None else "N/A"


def render_markdown(report: dict) -> str:
    lines: list[str] = []
    lines.append("# Release Stability Audit Report")
    lines.append("")
    lines.append(f"Generated at: {report['generated_at']}")
    lines.append(f"Neo4j connected: {report['neo4j_connected']}")
    lines.append("")

    pr = report["product_registry"]
    lines.append("## Product Registry Audit")
    if pr.get("status") != "ok":
        lines.append(f"- status: {pr.get('status')} — {pr.get('message', '')}")
    else:
        lines.append(f"- Product total: {pr['product_total']}")
        lines.append(f"- SupplementProduct total: {pr['supplement_total']}")
        lines.append(f"- current-looking Product count: {pr['current_looking_count']}")
        lines.append(f"- status_conflict_flag=true count: {pr['status_conflict_count']}")
        lines.append(f"- status_suffix_raw non-empty count: {pr['status_suffix_non_empty_count']}")
        lines.append(f"- historical/inactive (suffix keyword, no conflict flag) count: {pr['historical_or_inactive_count']}")
        lines.append(f"- missing record_type (Product): {pr['missing_record_type_product']}")
        lines.append(f"- missing record_type (SupplementProduct): {pr['missing_record_type_supplement']}")
        lines.append(f"- missing official source url (Product): {pr['missing_official_source_url_product']}")
        lines.append(f"- alias-bearing Product count: {pr['alias_bearing_product_count']}")
        lines.append(f"- alias-bearing SupplementProduct count: {pr['alias_bearing_supplement_count']}")
        if pr["status_conflict_records"]:
            lines.append("")
            lines.append("### status_conflict_flag=true records")
            for row in pr["status_conflict_records"]:
                lines.append(f"- {row.get('name')} | license_no={row.get('license_no')} | status={row.get('status')} | suffix={row.get('status_suffix_raw')}")
        if pr["historical_or_inactive_records"]:
            lines.append("")
            lines.append("### historical/inactive records (suffix keyword, not flagged as conflict)")
            for row in pr["historical_or_inactive_records"][:50]:
                lines.append(f"- {row.get('name')} | license_no={row.get('license_no')} | status={row.get('status')} | suffix={row.get('status_suffix_raw')}")
    lines.append("")

    rs = report["retrieval_structure"]
    lines.append("## Retrieval Structural Audit")
    if rs.get("status") != "ok":
        lines.append(f"- status: {rs.get('status')}")
    else:
        lines.append(f"- Product exact-name unique: {rs['product_exact_name_unique']}")
        lines.append(f"- SupplementProduct exact-name unique: {rs['supplement_exact_name_unique']}")
        lines.append(f"- license_no duplicates: {len(rs['license_no_duplicates'])}")
        lines.append(f"- Product normalized-name collisions: {len(rs['product_normalized_name_collisions'])}")
        lines.append(f"- SupplementProduct normalized-name collisions: {len(rs['supplement_normalized_name_collisions'])}")
        if rs["product_normalized_name_collisions"]:
            lines.append("")
            lines.append("### Product normalized-name collisions")
            for name, count in list(rs["product_normalized_name_collisions"].items())[:30]:
                lines.append(f"- {name!r}: {count} 筆")
    lines.append("")

    ic = report["ingredient_coverage"]
    lines.append("## Ingredient Coverage Audit")
    if ic.get("status") != "ok":
        lines.append(f"- status: {ic.get('status')}")
    else:
        lines.append(f"- Coverage: {ic['has_effect_covered']}/{ic['total_checked']} ({ic['has_effect_coverage_ratio']:.0%})")
        lines.append("")
        lines.append("| ingredient | KG node found | HAS_EFFECT count | CONFLICTS_WITH count | canonical alias used |")
        lines.append("|---|---|---|---|---|")
        for row in ic["rows"]:
            lines.append(
                f"| {row['ingredient']} | {row['kg_node_found']} | {row['has_effect_count']} | "
                f"{row['conflicts_with_count']} | {row['canonical_alias_used']} |"
            )
    lines.append("")

    intc = report["interaction_coverage"]
    lines.append("## Interaction Coverage Audit")
    for pair in intc.get("known_pairs", []):
        lines.append(
            f"- {pair['pair']}: forward={pair['forward_assessed_count']}, backward={pair['backward_assessed_count']}, "
            f"order_independent={pair['order_independent']}"
        )
    lines.append("")

    up = report["usage_parser"]
    lines.append("## Usage Parser Audit")
    lines.append(f"- All expected non-conflicts hold: {up['all_expected_non_conflicts_hold']}")
    for case in up["cases"]:
        lines.append(
            f"- {case['case']}: usage={case['usage']!r}, conflict={case['usage_conflict']}, "
            f"serving_size={case['serving_size_text']!r}, maximum_limit={case['maximum_limit_text']!r}, "
            f"has_recommended_dosage={case['has_recommended_dosage']} (expected: {case['expected']})"
        )
    lines.append("")

    cg = report["conversation_guard"]
    lines.append("## Conversation Audit")
    lines.append(f"- All non-actionable fixtures intercepted: {cg['all_non_actionable_intercepted']}")
    lines.append(f"- No false positives on real questions: {cg['no_false_positives_on_real_questions']}")
    for row in cg["non_actionable_fixtures"]:
        lines.append(f"  - {row['text']!r}: intercepted={row['intercepted']} (kind={row['classified_kind']})")
    for row in cg["must_not_intercept_fixtures"]:
        lines.append(f"  - {row['text']!r}: wrongly_intercepted={row['wrongly_intercepted']}")
    lines.append("")

    pc = report["package_claims"]
    lines.append("## Package Claim Audit")
    lines.append(f"- All expectations met: {pc['all_expectations_met']}")
    for row in pc["cases"]:
        lines.append(
            f"  - {row['text']!r} ({row['field']}): expected_is_claim={row['expected_is_claim']}, "
            f"actual_is_claim={row['actual_is_claim']}, match={row['matches_expectation']}"
        )
    lines.append("")

    return "\n".join(lines)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    report = run_full_audit()

    json_path = RESULTS_DIR / "release_stability_latest.json"
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)

    md_path = RESULTS_DIR / "release_stability_latest.md"
    with md_path.open("w", encoding="utf-8") as f:
        f.write(render_markdown(report))

    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")


if __name__ == "__main__":
    main()
