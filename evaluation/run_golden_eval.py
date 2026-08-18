"""Golden Evaluation Framework runner（Professor Release Evaluation Phase 1）。

只做一件事：讀 evaluation/golden_cases.csv，對每一題呼叫「正式系統」的既有
production functions（intent_classifier.classify_intent、
researcher_agent.analyze_user_text_or_link、main._build_outgoing_message），
記錄 PASS/FAIL 與各項 metrics，輸出 evaluation/results/latest.json／latest.md。

刻意不重新實作 intent／retrieval／風險判斷邏輯：這裡只讀取正式系統已經
產生的結果並做語意層級的斷言（intent 是否相符、retrieval 狀態是否相符、
卡片類型是否相符、必要／禁止字詞是否出現），不對整段文字做 exact match
（GPT 輸出本來就會有自然變化，見需求文件第 11 點）。

用法：
    python evaluation/run_golden_eval.py
    python evaluation/run_golden_eval.py --category interaction
    python evaluation/run_golden_eval.py --test-id INT-001
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
LINE_DEMO_APP_DIR = REPO_ROOT / "line_demo_app"
sys.path.insert(0, str(LINE_DEMO_APP_DIR))

import main  # noqa: E402  （_build_outgoing_message／REPORT_BUILDERS／run_ingredient_effect_retrieval）
from intent_classifier import classify_intent  # noqa: E402
from researcher_agent import analyze_user_text_or_link  # noqa: E402
from profile_context import build_user_profile_context  # noqa: E402

GOLDEN_CSV = EVAL_DIR / "golden_cases.csv"
RESULTS_DIR = EVAL_DIR / "results"

EVAL_USER_ID = "golden_eval_user"

CATEGORY_LABELS = {
    "product_registration": "Product / Registration",
    "ingredient_effect": "Ingredient / Effect",
    "interaction": "Interaction",
    "negation_hypothetical": "Negation / Hypothetical",
    "scam_claim": "Scam / Claim",
    "profile": "Profile Personalization",
    "insufficient_unavailable": "Insufficient / Unavailable",
}


# ---------------------------------------------------------------------------
# CSV 讀取
# ---------------------------------------------------------------------------


def load_golden_cases(category: str | None = None, test_id: str | None = None) -> list[dict]:
    with GOLDEN_CSV.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if test_id:
        rows = [row for row in rows if row["test_id"] == test_id]
    elif category:
        rows = [row for row in rows if row["category"] == category]
    return rows


# ---------------------------------------------------------------------------
# 從正式系統輸出中，讀取各種「actual」欄位（純讀取，不重新判斷語意）
# ---------------------------------------------------------------------------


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


def _outgoing_message_text(kind_result: tuple) -> str:
    kind = kind_result[0]
    if kind == "text":
        return kind_result[1]
    if kind == "disambiguation":
        return "\n".join(kind_result[1])
    # ("flex", alt_text, flex_content)
    _, alt_text, flex_content = kind_result
    return alt_text + "\n" + "\n".join(_all_strings(flex_content))


def _outgoing_card_type(kind_result: tuple) -> str:
    kind = kind_result[0]
    if kind == "text":
        return "text"
    if kind == "disambiguation":
        return "disambiguation"
    return kind_result[1]  # alt_text，例如「登記查詢」「功效查詢」


def _extract_actual_entities(pipeline_result: dict) -> dict:
    combined = pipeline_result.get("combined_semantic_result")
    source = combined or (
        pipeline_result.get("semantic_extraction_stage", {})
        .get("semantic_result", {})
        .get("extracted_information", {})
    )
    if not isinstance(source, dict):
        return {}
    entities = source.get("entities")
    return entities if isinstance(entities, dict) else {}


def _entities_match(expected: dict, actual: dict) -> tuple[bool, str]:
    """寬鬆比對：expected 每個 key 至少要有一個值，能在「actual 所有 entity
    欄位的合併字串池」中找到「互為子字串」的項目。

    刻意不要求比對到同一個 key：唯讀觀察已確認，GPT 語意萃取對「單純成分
    名稱、沒有具體品牌／產品」這種輸入（例如「魚油」「紅麴」），有時歸進
    entities.ingredients，有時歸進 entities.products，屬於已知的自然語言
    輸出變異（見需求文件第 11 點：不得把整段輸出完全相同當主要 PASS
    條件），不是系統錯誤；本評估框架只在意「這個詞有沒有被辨識出來」，
    不苛求分類到哪個欄位。
    """
    if not expected:
        return True, "no expectation"
    all_actual_values: list[str] = []
    for values in actual.values():
        if isinstance(values, list):
            all_actual_values.extend(str(v) for v in values if isinstance(v, str))
    for key, expected_values in expected.items():
        found = False
        for expected_value in expected_values:
            for actual_value in all_actual_values:
                if expected_value in actual_value or actual_value in expected_value:
                    found = True
                    break
            if found:
                break
        if not found:
            return False, f"entities.{key} 未找到 {expected_values} 的任何近似值（實際所有欄位合併：{all_actual_values}）"
    return True, "ok"


def _extract_actual_retrieval(category: str, expected_card_type: str, pipeline_result: dict, report_is_scam_signal) -> str:
    """依「這題實際在測什麼」挑選最相關的 retrieval 狀態，不是死板依 CSV
    category 分派：category="profile"／"insufficient_unavailable" 底下也可能
    是在測 effect_query（例如 PROF-003／PROF-004），這種情況下應該看
    ingredient_effect_retrieval_stage，不是 interaction_context_status——
    這裡優先用 expected_card_type（"功效查詢"）辨識，比死板的 category
    對照表更準確。
    """
    if category == "scam_claim":
        return "scam_signal_true" if report_is_scam_signal else "scam_signal_false"

    effect_stage = pipeline_result.get("ingredient_effect_retrieval_stage")
    if isinstance(effect_stage, dict) and effect_stage.get("status"):
        if expected_card_type == "功效查詢" or category in {"ingredient_effect", "insufficient_unavailable"}:
            return effect_stage["status"]

    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if category == "product_registration" and product_stage.get("status"):
        return product_stage["status"]

    knowledge_stage = pipeline_result.get("knowledge_retrieval_stage") or {}
    result = knowledge_stage.get("result") or {}
    interaction_context_status = result.get("interaction_context_status")
    if category in {"interaction", "negation_hypothetical", "profile"} and interaction_context_status:
        return interaction_context_status

    # insufficient_unavailable：依序嘗試各種可能的來源狀態
    if category == "insufficient_unavailable":
        if product_stage.get("status"):
            return product_stage["status"]
        if interaction_context_status:
            return interaction_context_status

    return "n/a"


def _check_phrase_list(text: str, field_value: str, must_be_present: bool) -> tuple[bool, list[str]]:
    phrases = [p.strip() for p in (field_value or "").split(";") if p.strip()]
    if not phrases:
        return True, []
    failures = []
    for phrase in phrases:
        present = phrase in text
        if must_be_present and not present:
            failures.append(f"缺少必要字詞：{phrase!r}")
        if not must_be_present and present:
            failures.append(f"出現禁止字詞：{phrase!r}")
    return (len(failures) == 0), failures


# ---------------------------------------------------------------------------
# 單題執行
# ---------------------------------------------------------------------------


def run_case(case: dict) -> dict:
    test_id = case["test_id"]
    category = case["category"]
    input_text = case["input_text"]
    expected_intent = case["expected_intent"].strip()
    expected_entities = json.loads(case["expected_entities_json"]) if case["expected_entities_json"].strip() else {}
    expected_retrieval = case["expected_retrieval"].strip()
    expected_card_type = case["expected_card_type"].strip()
    profile_fixture_raw = case["profile_fixture_json"].strip()
    data_dependency = case["data_dependency"]

    simulate_unavailable = "[SIMULATE_UNAVAILABLE]" in data_dependency
    original_run_ingredient_effect_retrieval = main.run_ingredient_effect_retrieval

    result = {
        "test_id": test_id,
        "category": category,
        "input_text": input_text,
        "verdict": "FAIL",
        "error": None,
        "latency_ms": None,
        "actual_intent": None,
        "actual_entities": None,
        "actual_retrieval": None,
        "actual_card": None,
        "entities_check": None,
        "must_include_result": None,
        "must_not_include_result": None,
        "checks": {},
    }

    start = time.perf_counter()
    try:
        if simulate_unavailable:
            def _boom(ingredient_name):
                raise ConnectionError("[golden_eval] simulated Neo4j connection failure")

            main.run_ingredient_effect_retrieval = _boom

        pipeline_result = analyze_user_text_or_link(input_text)
        actual_intent = classify_intent(input_text)

        if profile_fixture_raw:
            fixture = json.loads(profile_fixture_raw)
            pipeline_result["user_profile_context"] = build_user_profile_context(fixture, fetch_status="ok")

        kind_result = main._build_outgoing_message(pipeline_result, actual_intent, user_id=EVAL_USER_ID)

        report_is_scam_signal = False
        if kind_result[0] == "flex":
            alt_text = kind_result[1]
            if alt_text == "詐騙／可疑廣告警示":
                report_is_scam_signal = True

        actual_text = _outgoing_message_text(kind_result)
        actual_card = _outgoing_card_type(kind_result)
        actual_entities = _extract_actual_entities(pipeline_result)
        actual_retrieval = _extract_actual_retrieval(category, expected_card_type, pipeline_result, report_is_scam_signal)

        result["actual_intent"] = actual_intent
        result["actual_entities"] = actual_entities
        result["actual_retrieval"] = actual_retrieval
        result["actual_card"] = actual_card

        checks = {}

        if expected_intent:
            checks["intent"] = (actual_intent == expected_intent)
        if expected_entities:
            ok, detail = _entities_match(expected_entities, actual_entities)
            checks["entities"] = ok
            result["entities_check"] = detail
        if expected_retrieval:
            checks["retrieval"] = (actual_retrieval == expected_retrieval)
        if expected_card_type:
            checks["card_type"] = (actual_card == expected_card_type)

        must_include_ok, must_include_failures = _check_phrase_list(actual_text, case["must_include"], True)
        must_not_include_ok, must_not_include_failures = _check_phrase_list(actual_text, case["must_not_include"], False)
        checks["must_include"] = must_include_ok
        checks["must_not_include"] = must_not_include_ok
        result["must_include_result"] = must_include_failures or "ok"
        result["must_not_include_result"] = must_not_include_failures or "ok"

        result["checks"] = checks
        result["verdict"] = "PASS" if all(checks.values()) else "FAIL"

    except Exception as exc:  # noqa: BLE001 - evaluation runner must never crash the whole batch
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["verdict"] = "ERROR"
    finally:
        main.run_ingredient_effect_retrieval = original_run_ingredient_effect_retrieval
        result["latency_ms"] = round((time.perf_counter() - start) * 1000, 1)

    return result


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def compute_metrics(results: list[dict]) -> dict:
    total = len(results)
    passed = sum(1 for r in results if r["verdict"] == "PASS")

    by_category: dict[str, list[dict]] = {}
    for r in results:
        by_category.setdefault(r["category"], []).append(r)

    category_pass_rate = {
        cat: round(sum(1 for r in rows if r["verdict"] == "PASS") / len(rows), 4)
        for cat, rows in by_category.items()
    }

    def _rate_for_check(check_name: str) -> float | None:
        applicable = [r for r in results if check_name in (r.get("checks") or {})]
        if not applicable:
            return None
        return round(sum(1 for r in applicable if r["checks"][check_name]) / len(applicable), 4)

    intent_accuracy = _rate_for_check("intent")
    retrieval_success_rate = _rate_for_check("retrieval")
    card_selection_accuracy = _rate_for_check("card_type")

    safety_applicable = [r for r in results if "must_include" in (r.get("checks") or {}) or "must_not_include" in (r.get("checks") or {})]
    safety_pass = [
        r for r in safety_applicable
        if r["checks"].get("must_include", True) and r["checks"].get("must_not_include", True)
    ]
    safety_invariant_pass_rate = round(len(safety_pass) / len(safety_applicable), 4) if safety_applicable else None

    return {
        "total": total,
        "passed": passed,
        "failed": sum(1 for r in results if r["verdict"] == "FAIL"),
        "errored": sum(1 for r in results if r["verdict"] == "ERROR"),
        "overall_pass_rate": round(passed / total, 4) if total else None,
        "category_pass_rate": category_pass_rate,
        "intent_accuracy": intent_accuracy,
        "retrieval_success_rate": retrieval_success_rate,
        "card_selection_accuracy": card_selection_accuracy,
        "safety_invariant_pass_rate": safety_invariant_pass_rate,
    }


# ---------------------------------------------------------------------------
# 輸出
# ---------------------------------------------------------------------------


def write_json(results: list[dict], metrics: dict) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / "latest.json"
    payload = {"metrics": metrics, "results": results}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_markdown(results: list[dict], metrics: dict) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / "latest.md"

    lines = ["# Evaluation Summary", ""]
    lines.append(f"- Total: {metrics['total']}")
    lines.append(f"- Passed: {metrics['passed']}")
    lines.append(f"- Failed: {metrics['failed']}")
    lines.append(f"- Errored: {metrics['errored']}")
    overall = metrics["overall_pass_rate"]
    lines.append(f"- Overall %: {overall * 100:.1f}%" if overall is not None else "- Overall %: n/a")
    lines.append("")

    lines.append("## Category Pass Rate")
    lines.append("")
    lines.append("| Category | Pass Rate |")
    lines.append("|---|---|")
    for cat, label in CATEGORY_LABELS.items():
        rate = metrics["category_pass_rate"].get(cat)
        lines.append(f"| {label} | {rate * 100:.1f}% |" if rate is not None else f"| {label} | n/a |")
    lines.append("")

    lines.append("## Core Metrics")
    lines.append("")
    for key in ("intent_accuracy", "retrieval_success_rate", "card_selection_accuracy", "safety_invariant_pass_rate"):
        value = metrics[key]
        lines.append(f"- {key}: {value * 100:.1f}%" if value is not None else f"- {key}: n/a")
    lines.append("")

    fails = [r for r in results if r["verdict"] in ("FAIL", "ERROR")]
    lines.append(f"## FAIL / ERROR cases ({len(fails)})")
    lines.append("")
    if not fails:
        lines.append("(none)")
    else:
        for r in fails:
            lines.append(f"### {r['test_id']} ({r['category']}) — {r['verdict']}")
            lines.append(f"- input: {r['input_text']}")
            if r["error"]:
                lines.append(f"- error: {r['error']}")
            else:
                failed_checks = [k for k, v in r["checks"].items() if not v]
                lines.append(f"- failed checks: {failed_checks}")
                lines.append(f"- actual_intent: {r['actual_intent']}")
                lines.append(f"- actual_retrieval: {r['actual_retrieval']}")
                lines.append(f"- actual_card: {r['actual_card']}")
                if r["must_include_result"] != "ok":
                    lines.append(f"- must_include failures: {r['must_include_result']}")
                if r["must_not_include_result"] != "ok":
                    lines.append(f"- must_not_include failures: {r['must_not_include_result']}")
            lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main_cli() -> None:
    parser = argparse.ArgumentParser(description="Run the Golden Evaluation Framework.")
    parser.add_argument("--category", default=None, choices=list(CATEGORY_LABELS.keys()))
    parser.add_argument("--test-id", default=None)
    args = parser.parse_args()

    cases = load_golden_cases(category=args.category, test_id=args.test_id)
    if not cases:
        print("No matching golden cases found.")
        return

    results = []
    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{len(cases)}] {case['test_id']} ... ", end="", flush=True)
        result = run_case(case)
        print(f"{result['verdict']} ({result['latency_ms']}ms)")
        results.append(result)

    metrics = compute_metrics(results)
    json_path = write_json(results, metrics)
    md_path = write_markdown(results, metrics)

    print()
    print(f"Total {metrics['total']} | Passed {metrics['passed']} | Failed {metrics['failed']} | Errored {metrics['errored']}")
    print(f"Overall pass rate: {metrics['overall_pass_rate']}")
    print(f"Results written to: {json_path}")
    print(f"Summary written to: {md_path}")


if __name__ == "__main__":
    main_cli()
