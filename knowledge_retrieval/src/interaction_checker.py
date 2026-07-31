from __future__ import annotations

from config.settings import SUPPORTED_PREDICATES
from .query_builder import build_knowledge_query
from .result_formatter import build_knowledge_result
from .adapters.local_csv_adapter import LocalCsvAdapter
from .adapters.base_adapter import KnowledgeAdapter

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


def _debug_log_knowledge_query(query: dict, interactions: list[dict], knowledge_status: str) -> None:
    """輸出知識庫（本地交互作用資料集）查詢的除錯資訊（需求規格書第 4 點）。"""
    banner = "=" * 26
    print(
        f"\n{banner}\n【Supabase】\n{banner}\n"
        f"查詢關鍵字（subjects）：{query.get('subjects')}\n"
        f"查詢關鍵字（objects）：{query.get('objects')}\n"
        f"查詢的交互作用類型（predicates）：{query.get('predicates')}\n"
        f"找到幾筆資料：{len(interactions)}\n"
        f"查詢狀態：{knowledge_status}\n"
        f"查詢內容：{interactions}\n"
    )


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

    for interaction in interactions:
        interaction["severity"] = _severity_for_interaction(interaction)

    knowledge_status = "not_found"
    if interactions:
        knowledge_status = "partial"

    _debug_log_knowledge_query(query, interactions, knowledge_status)

    return {
        "query": query,
        "interaction_results": interactions,
        "knowledge_status": knowledge_status,
    }
