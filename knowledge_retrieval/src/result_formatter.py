from __future__ import annotations

from config.settings import KNOWLEDGE_SOURCE_NAME


def build_knowledge_result(
    query: dict,
    interaction_results: list[dict],
    warnings: list[str] | None = None,
    adapter_name: str = "local_csv",
    fallback: dict | None = None,
) -> dict:
    warnings = warnings or []
    total_found = len(interaction_results)
    high_count = sum(1 for item in interaction_results if item.get("severity") == "high")
    medium_count = sum(1 for item in interaction_results if item.get("severity") == "medium")
    low_count = sum(1 for item in interaction_results if item.get("severity") == "low")
    unknown_count = sum(1 for item in interaction_results if item.get("severity") == "unknown")

    knowledge_status = "not_found"
    if total_found > 0:
        knowledge_status = "partial"

    if not warnings:
        warnings = [
            "目前知識庫內容尚未完整，查無資料不代表沒有風險。",
            "本結果為初步資訊整理，不能取代醫師或藥師判斷。",
        ]

    if total_found == 0:
        warnings.insert(
            0,
            "目前知識庫未找到明確交互作用，不代表沒有風險。",
        )

    source_dataset = "health_triples_with_reasons.csv"
    if adapter_name == "neo4j":
        source_dataset = "neo4j_health_interaction_graph"
    elif adapter_name == "local_csv_fallback":
        source_dataset = "health_triples_with_reasons.csv"

    result = {
        "status": "success",
        "knowledge_status": knowledge_status,
        "source": {
            "adapter": adapter_name,
            "dataset": source_dataset,
        },
        "query": query,
        "interaction_results": interaction_results,
        "summary": {
            "total_found": total_found,
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
            "unknown_count": unknown_count,
        },
        "warnings": warnings,
    }

    if fallback is not None:
        result["fallback"] = fallback

    return result
