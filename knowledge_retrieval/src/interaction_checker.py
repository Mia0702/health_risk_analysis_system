from __future__ import annotations

from config.settings import SUPPORTED_PREDICATES
from .query_builder import build_knowledge_query
from .result_formatter import build_knowledge_result
from .adapters.local_csv_adapter import LocalCsvAdapter, normalize_term
from .adapters.base_adapter import KnowledgeAdapter
from .interaction_context_classifier import classify_interaction_context
from config.entity_aliases import get_aliases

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


def _debug_log_interaction_context(context: dict, assessed: list[dict]) -> None:
    banner = "=" * 26
    print(
        f"\n{banner}\n【Interaction Context】\n{banner}\n"
        f"interaction_context_status：{context.get('interaction_context_status')}\n"
        f"interaction_risk_scope：{context.get('interaction_risk_scope')}\n"
        f"confirmed_user_items：{context.get('confirmed_user_items')}\n"
        f"negated_user_items：{context.get('negated_user_items')}\n"
        f"requested_pair_items：{context.get('requested_pair_items')}\n"
        f"assessed_interactions 筆數：{len(assessed)}\n"
    )


def _term_matches_object(object_text: str, term: str) -> bool:
    if not object_text or not term:
        return False
    normalized_object = normalize_term(object_text)
    if normalized_object == normalize_term(term):
        return True
    for alias in get_aliases(term):
        if normalized_object == normalize_term(alias):
            return True
    return False


def _filter_interactions_by_objects(interactions: list[dict], active_terms: list[str]) -> list[dict]:
    if not active_terms:
        return []
    return [
        interaction
        for interaction in interactions
        if any(_term_matches_object(interaction.get("object", ""), term) for term in active_terms)
    ]


def check_interactions(
    extracted_information: dict,
    adapter: KnowledgeAdapter | None = None,
    debug: bool = False,
) -> dict:
    query = build_knowledge_query(extracted_information)
    subjects = query["subjects"]
    objects = query["objects"]
    predicates = query["predicates"]
    raw_text = query.get("raw_text", "")

    # 語意萃取有時會把使用者一次提到的兩項東西（例如「魚油和紅麴可以一起吃嗎」）
    # 都標成 products，導致兩者都變成 subjects，objects 因此是空的——這不代表
    # 使用者沒有指定搭配對象，只是這兩項剛好都被歸類成「產品／成分」而非
    # 「藥物／食物／保健品」。這裡在 objects 真的是空、且 subjects 有 2 項以上
    # 時，把其餘 subjects 一併視為候選的搭配對象，讓後續的 interaction context
    # 判定與資料庫查詢能正確辨識出這是在問哪一組搭配，而不是把每個 subject
    # 各自完整的交互作用清單全部混在一起顯示。
    cross_subject_candidates = subjects[1:] if (not objects and len(subjects) >= 2) else []

    adapter_to_use = _resolve_adapter(adapter)
    # potential_interactions：資料庫中「查得到」的候選交互作用，只要有成分
    # （subjects）就可以查，允許 objects 是空的（此時只用成分比對），供
    # product_only 情境顯示提醒用；但這批資料本身不能直接當成使用者目前
    # 確實具有的交互作用（見下方 assessed_interactions 的區分）。
    potential_interactions = adapter_to_use.find_interactions(
        subjects=subjects,
        objects=objects or cross_subject_candidates,
        predicates=predicates,
        debug=debug,
    )

    for interaction in potential_interactions:
        interaction["severity"] = _severity_for_interaction(interaction)

    # 核心原則：「查得到可能交互作用」不等於「使用者目前確實正在同時使用」。
    # 只有使用者明確詢問的搭配（pair_query）或明確確認正在同時使用的項目
    # （confirmed_co_use），才可以進入 assessed_interactions（計分依據）；
    # product_only／uncertain 一律不計分，即使 potential_interactions 非空。
    context = classify_interaction_context(raw_text, subjects, objects or cross_subject_candidates)
    status = context["interaction_context_status"]

    if status == "confirmed_co_use":
        active_terms = context["confirmed_user_items"]
    elif status == "pair_query":
        active_terms = context["requested_pair_items"]
    else:
        active_terms = []

    assessed_interactions = _filter_interactions_by_objects(potential_interactions, active_terms)
    confirmed_interactions = (
        _filter_interactions_by_objects(potential_interactions, context["confirmed_user_items"])
        if status == "confirmed_co_use"
        else []
    )

    knowledge_status = "not_found"
    if potential_interactions:
        knowledge_status = "partial"

    _debug_log_knowledge_query(query, potential_interactions, knowledge_status)
    _debug_log_interaction_context(context, assessed_interactions)

    return {
        "query": query,
        "interaction_results": potential_interactions,
        "potential_interactions": potential_interactions,
        "assessed_interactions": assessed_interactions,
        "confirmed_interactions": confirmed_interactions,
        "knowledge_status": knowledge_status,
        "interaction_context_status": context["interaction_context_status"],
        "interaction_risk_scope": context["interaction_risk_scope"],
        "user_mentioned_items": context["user_mentioned_items"],
        "confirmed_user_items": context["confirmed_user_items"],
        "negated_user_items": context["negated_user_items"],
        "requested_pair_items": context["requested_pair_items"],
    }
