from __future__ import annotations

from config.settings import KNOWLEDGE_SOURCE_NAME


def build_knowledge_result(
    query: dict,
    interaction_results: list[dict],
    warnings: list[str] | None = None,
    potential_interactions: list[dict] | None = None,
    assessed_interactions: list[dict] | None = None,
    confirmed_interactions: list[dict] | None = None,
    interaction_context_status: str | None = None,
    interaction_risk_scope: str | None = None,
    user_mentioned_items: list[str] | None = None,
    confirmed_user_items: list[str] | None = None,
    negated_user_items: list[str] | None = None,
    requested_pair_items: list[str] | None = None,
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

    return {
        "status": "success",
        "knowledge_status": knowledge_status,
        "source": {
            "adapter": "local_csv",
            "dataset": "health_triples_with_reasons.csv",
        },
        "query": query,
        "interaction_results": interaction_results,
        # potential/assessed/confirmed 的區分見 interaction_checker.check_interactions()：
        # potential 是資料庫查得到的候選資料，assessed 才是真正計入風險分數的子集。
        "potential_interactions": potential_interactions if potential_interactions is not None else interaction_results,
        "assessed_interactions": assessed_interactions if assessed_interactions is not None else [],
        "confirmed_interactions": confirmed_interactions if confirmed_interactions is not None else [],
        "interaction_context_status": interaction_context_status,
        "interaction_risk_scope": interaction_risk_scope,
        "user_mentioned_items": user_mentioned_items or [],
        "confirmed_user_items": confirmed_user_items or [],
        "negated_user_items": negated_user_items or [],
        "requested_pair_items": requested_pair_items or [],
        "summary": {
            "total_found": total_found,
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
            "unknown_count": unknown_count,
        },
        "warnings": warnings,
    }
