from __future__ import annotations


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
    medium_count = sum(
        1 for item in interaction_results if item.get("severity") == "medium"
    )
    low_count = sum(1 for item in interaction_results if item.get("severity") == "low")
    unknown_count = sum(
        1 for item in interaction_results if item.get("severity") == "unknown"
    )

    knowledge_status = "partial" if total_found > 0 else "not_found"

    if not warnings:
        warnings = [
            "Knowledge Retrieval uses a limited dataset and is not medical advice.",
            "Absence of a match does not prove that the product, food, or drug is safe.",
        ]

    if total_found == 0:
        warnings.insert(
            0,
            "No explicit interaction was found in the knowledge base, but this does not mean there is no risk.",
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
