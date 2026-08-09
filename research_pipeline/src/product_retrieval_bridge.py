from __future__ import annotations

from src.tool_importer import load_tool_module


def _label_information_from_source(source: dict) -> dict:
    """從語意萃取結果（combined 或原始）取出 label_information，不影響既有的
    knowledge_bridge 正規化邏輯（該邏輯只保留 ingredients，不含品牌/產品名稱）。
    """
    if not isinstance(source, dict):
        return {}

    if "combined_label_information" in source:
        combined = source.get("combined_label_information") or []
        if isinstance(combined, dict):
            combined = [combined]
        if isinstance(combined, list):
            for item in combined:
                if not isinstance(item, dict):
                    continue
                label_info = item.get("label_information") if "label_information" in item else item
                if isinstance(label_info, dict) and (label_info.get("brand_name") or label_info.get("product_name")):
                    return label_info
        return {}

    label_info = source.get("label_information")
    return label_info if isinstance(label_info, dict) else {}


def extract_brand_and_product(semantic_result: dict, combined_semantic_result: dict | None) -> tuple[str | None, str | None]:
    """依優先使用合併後（圖文合併）語意結果，取出品牌與產品名稱，供 Retriever 查詢使用。"""
    source = combined_semantic_result if combined_semantic_result else (
        semantic_result.get("extracted_information", {}) if isinstance(semantic_result, dict) else {}
    )
    label_info = _label_information_from_source(source)
    brand_name = label_info.get("brand_name") or None
    product_name = label_info.get("product_name") or None
    return brand_name, product_name


def run_product_retrieval(brand_name: str | None, product_name: str | None) -> dict:
    """呼叫 knowledge_retrieval 的 Retriever 層，依 Supabase → Neo4j 優先順序查詢產品資訊。

    這一步必須排在語意萃取（Entity Extraction）之後、report_agent 產生回答之前，
    確保「先查資料庫，LLM 只負責整理」的順序，而不是讓 LLM 直接憑空回答。
    """
    module = load_tool_module("knowledge_retrieval")
    retrieve_product_info = getattr(module, "retrieve_product_info")
    return retrieve_product_info(
        brand_name=brand_name,
        product_name=product_name,
        save_outputs=True,
    )


def run_similar_brand_candidate_search(
    brand_name: str | None, product_name: str | None, max_results: int = 3
) -> dict:
    """ingredient_query 專用：既有嚴格查詢（run_product_retrieval）查無資料時，
    才由呼叫端另外呼叫這裡，尋找「品牌相符、品名僅相似」的候選產品供使用者確認。
    不影響 run_product_retrieval() 本身的查詢順序與行為。
    """
    module = load_tool_module("knowledge_retrieval")
    find_similar_brand_candidates = getattr(module, "find_similar_brand_candidates")
    return find_similar_brand_candidates(
        brand_name=brand_name,
        product_name=product_name,
        max_results=max_results,
    )


def run_product_lookup_by_stable_id(stable_id: str | None) -> dict | None:
    """使用者從候選清單確認某一項產品後，依 stable_id 精確取得該產品完整資料。"""
    module = load_tool_module("knowledge_retrieval")
    find_product_by_stable_id = getattr(module, "find_product_by_stable_id")
    return find_product_by_stable_id(stable_id=stable_id)


def run_exact_product_ingredient_enrichment(
    permit_number: str | None, product_name: str, applicant: str | None
) -> dict:
    """ingredient_query 專用：已透過 stable_id 精確確認產品身分，但該筆紀錄
    自己沒有 verified_ingredients 時，對「同一產品身分」分別、獨立查詢 TFDA
    與 Neo4j（不透過 run_product_retrieval() 的 Supabase→Neo4j→TFDA
    「第一個找到就停止」鏈路，避免 Supabase 找到但沒有成分時，TFDA／Neo4j
    永遠沒有機會被查詢）。
    """
    module = load_tool_module("knowledge_retrieval")
    retrieve_exact_product_ingredient_enrichment = getattr(
        module, "retrieve_exact_product_ingredient_enrichment"
    )
    return retrieve_exact_product_ingredient_enrichment(
        permit_number=permit_number,
        product_name=product_name,
        applicant=applicant,
    )


def run_profile_relevant_interaction_lookup(subjects: list[str], profile_items: list[str]) -> list[dict]:
    """LINE 個人化安全設定檔專用：查詢本次產品／成分與使用者設定檔中既有項目
    之間的已知交互作用，供個人化提醒使用。"""
    module = load_tool_module("knowledge_retrieval")
    find_profile_relevant_interactions = getattr(module, "find_profile_relevant_interactions")
    return find_profile_relevant_interactions(subjects=subjects, profile_items=profile_items)
