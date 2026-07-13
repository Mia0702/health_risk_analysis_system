from __future__ import annotations

from config.settings import SUPPORTED_PREDICATES
from .query_builder import build_knowledge_query
from .result_formatter import build_knowledge_result
from .adapters.local_csv_adapter import LocalCsvAdapter
from .adapters.base_adapter import KnowledgeAdapter
from .source_resolver import resolve_sources
from .interaction_result_selector import select_best_interaction_results

SEVERITY_HIGH_KEYWORDS = [
    "出血",
    "血壓過低",
    "中毒",
    "肝損傷",
    "腎損傷",
    "休克",
    "致死",
]
SEVERITY_MEDIUM_KEYWORDS = [
    "腸胃不適",
    "影響吸收",
    "藥效改變",
    "噁心",
    "頭暈",
]


def _severity_for_interaction(interaction: dict) -> str:
    text = " ".join(
        [interaction.get("reason_mechanism", ""), interaction.get("symptoms", "")]
    )
    normalized = text.lower()

    for keyword in SEVERITY_HIGH_KEYWORDS:
        if keyword in normalized:
            return "high"

    if interaction.get("predicate") == "Contraindication_Drug":
        return "medium"

    for keyword in SEVERITY_MEDIUM_KEYWORDS:
        if keyword in normalized:
            return "medium"

    if interaction.get("predicate") in ["Contraindication_Food", "Contraindication_Supplement"]:
        return "low"

    return "unknown"


def _resolve_adapter(adapter: KnowledgeAdapter | None) -> KnowledgeAdapter:
    if adapter is not None:
        return adapter
    return LocalCsvAdapter()


def check_interactions(
    extracted_information: dict,
    adapter: KnowledgeAdapter | None = None,
    debug: bool = False,
) -> dict:
    query = build_knowledge_query(extracted_information)
    subjects = query["subjects"]
    objects = query["objects"]
    predicates = query["predicates"]

    adapter_to_use = _resolve_adapter(adapter)
    interactions = adapter_to_use.find_interactions(
        subjects=subjects,
        objects=objects,
        predicates=predicates,
        debug=debug,
    )

    query_mode = "specific_pair" if subjects and objects else "open_ended"
    related_results_available = False
    if query_mode == "specific_pair" and not interactions:
        related_results_available = bool(adapter_to_use.find_interactions(
            subjects=subjects, objects=[], predicates=predicates, max_results=1, debug=debug
        ))
    interactions = select_best_interaction_results(interactions, subjects, objects, query_mode)

    for interaction in interactions:
        interaction["severity"] = _severity_for_interaction(interaction)
        record_key = " ".join((interaction.get("subject", ""), interaction.get("object", "")))
        interaction["evidence_sources"] = resolve_sources("interaction_warning", record_key)

    knowledge_status = "not_found"
    if interactions:
        knowledge_status = "partial"

    return {
        "query": query,
        "interaction_results": interactions,
        "knowledge_status": knowledge_status,
        "interaction_query_mode": query_mode,
        "interaction_status": "found" if interactions else "not_found",
        "related_results_available": related_results_available,
    }
