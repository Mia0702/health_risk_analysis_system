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


def _entities_from_source(source: dict) -> dict:
    """取出這次語意萃取的 entities（優先使用圖文合併後的 combined_entities），
    供 product_name fallback 使用。
    """
    if not isinstance(source, dict):
        return {}
    if "combined_entities" in source:
        combined = source.get("combined_entities")
        return combined if isinstance(combined, dict) else {}
    entities = source.get("entities")
    return entities if isinstance(entities, dict) else {}


def _first_reasonable_product_entity(entities: dict) -> str | None:
    """entities.products 中第一個可合理作為產品查詢目標的項目。

    只讀取 entities.products（語意萃取本來就會把「產品」跟
    entities.ingredients「成分」分開判斷），不得把成分當成產品查詢目標，
    也不需要另外猜測或判斷哪個字詞「看起來比較像產品名稱」。
    """
    products = entities.get("products")
    if not isinstance(products, list):
        return None
    for item in products:
        if isinstance(item, str) and item.strip():
            return item.strip()
    return None


def _first_reasonable_brand_entity(entities: dict) -> str | None:
    """entities.brands 中第一個可合理作為品牌查詢目標的項目。

    Professor Release A2 Task 11：URL identity 真正修到底——根因之一是
    extract_brand_and_product() 先前只有 product_name 有 entities fallback，
    brand_name 完全沒有（見下方呼叫端），導致「網頁擷取結果只把品牌名稱
    放進 entities.brands、label_information.brand_name 是 None」的情況下，
    product_retrieval_stage 實際查詢時 brand_name 永遠是 None，即使
    entities 已經辨識到品牌，也完全不會拿去嘗試查詢資料庫。這裡補上與
    product_name 對稱的 fallback，純粹是欄位優先權邏輯，不影響已有
    label_information.brand_name 的既有行為。
    """
    brands = entities.get("brands")
    if not isinstance(brands, list):
        return None
    for item in brands:
        if isinstance(item, str) and item.strip():
            return item.strip()
    return None


# Professor Release Round B.2.9 Task A：泛用成分／類別詞彙不得單獨當作
# 「特定產品身分」送進 Product Retrieval——語意萃取有時會把使用者問題裡
# 提到的泛用成分（例如「還需要另外吃魚油嗎？」的「魚油」）誤放進
# entities.products，而不是 entities.ingredients。這類詞彙本身沒有辨識度，
# 拿去查產品資料庫時常常同時比對到多筆完全不相關的商業產品（見
# knowledge_retrieval_service.py::retrieve_product_info() 對每個來源都是
# "第一個候選就當作 found"），若沒有品牌陪同，就不能代表使用者在問某一個
# 特定商品。這裡刻意只列常見的泛用成分／類別詞彙，不是任何特定品牌／
# 產品名稱，也不是在建立醫療知識庫——與 main.py 內同名常數必須保持同步
# （見該檔案對應註解）。
_GENERIC_INGREDIENT_OR_CATEGORY_TERMS = {
    "魚油", "深海魚油", "omega-3", "omega3", "omega 3",
    "葉黃素", "紅麴", "紅曲",
    "維生素d", "維他命d", "維生素c", "維他命c", "維生素b", "維他命b",
    "dha", "epa", "益生菌", "膠原蛋白", "葡萄糖胺",
}


def _is_specific_product_identity(brand_name: str | None, product_name: str | None) -> bool:
    """product_name 是否足以代表「特定產品身分」，可以放心送進 Product
    Retrieval 當作查詢目標。

    只在完全沒有 brand_name 陪同、且 product_name 正規化後剛好等於已知的
    泛用成分／類別詞彙時，才視為不足以代表特定產品——這種情況通常是語意
    萃取把使用者問題裡的成分詞彙誤放進 entities.products，而不是使用者
    真的在問某個特定商品。只要有品牌陪同（例如「威望魚油」），或
    product_name 本身不是這類泛用詞彙，都視為足夠具體，交由既有 Product
    Retrieval／候選判斷機制處理，不另外攔截。
    """
    if brand_name and brand_name.strip():
        return True
    if not product_name:
        return False
    normalized = product_name.strip().lower()
    return normalized not in _GENERIC_INGREDIENT_OR_CATEGORY_TERMS


def extract_brand_and_product(semantic_result: dict, combined_semantic_result: dict | None) -> tuple[str | None, str | None]:
    """依優先使用合併後（圖文合併）語意結果，取出品牌與產品名稱，供 Retriever 查詢使用。

    P0 修正（product identity fallback）：語意萃取本身存在已知的不穩定性，
    有時 entities.products 已經正確辨識出產品名稱，但 label_information.
    product_name 卻是 None（例如「威望身寶寧有健康食品許可嗎？」）。

    Priority 1：label_information.product_name（已核對過的標示資訊，維持
    既有優先權，不變動任何現有行為）。
    Priority 2：只有 Priority 1 真的是空的，才 fallback 用 entities.products
    的第一筆當作查詢目標；不得使用 entities.ingredients（成分不是產品查詢
    目標），也不 hardcode 任何特定產品名稱，純粹是通用的欄位優先權邏輯。

    Round B.2.9 Task A：Priority 2 這個 fallback 額外加上
    _is_specific_product_identity() 判斷——entities.products 第一筆若是
    泛用成分／類別詞彙（例如「魚油」）且沒有品牌陪同，視為不足以代表特定
    產品身分，維持 product_name 為 None（Product Retrieval 正確 skip），
    不得誤送進資料庫查詢、比對到不相關的商業產品。Priority 1（label_information.
    product_name）完全不受影響，仍然一律採用。
    """
    source = combined_semantic_result if combined_semantic_result else (
        semantic_result.get("extracted_information", {}) if isinstance(semantic_result, dict) else {}
    )
    label_info = _label_information_from_source(source)
    brand_name = label_info.get("brand_name") or None
    product_name = label_info.get("product_name") or None

    # Task 11：brand_name 補上與 product_name 對稱的 entities fallback（見
    # _first_reasonable_brand_entity() 說明），避免 label_information 沒有
    # 品牌時，即使 entities.brands 已經辨識到品牌，也完全不會拿去查詢資料庫。
    if not brand_name:
        entities = _entities_from_source(source)
        brand_name = _first_reasonable_brand_entity(entities)

    if not product_name:
        entities = _entities_from_source(source)
        candidate_product_name = _first_reasonable_product_entity(entities)
        if candidate_product_name and _is_specific_product_identity(brand_name, candidate_product_name):
            product_name = candidate_product_name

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


def run_universal_product_identity_resolution(
    candidates: list[str], brand_hint: str | None = None
) -> dict:
    """Release Candidate R1 Section 6-13：Universal Router 判定為
    product-name-only、要走 Product Verification 時使用的精確、別名感知
    產品身分解析，見 knowledge_retrieval_service.resolve_product_identity_universal()。
    只供這條新路徑呼叫，不取代、也不影響 run_product_retrieval()
    本身（ingredient_query／registration_query／effect_query 等既有意圖
    繼續使用 run_product_retrieval()，行為完全不變）。
    """
    module = load_tool_module("knowledge_retrieval")
    resolve_product_identity_universal = getattr(module, "resolve_product_identity_universal")
    return resolve_product_identity_universal(candidates=candidates, brand_hint=brand_hint)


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


def run_ingredient_effect_retrieval(ingredient_name: str | None) -> dict:
    """effect_query 專用：呼叫 knowledge_retrieval 的 Neo4j Ingredient →
    HAS_EFFECT → Effect Retrieval（見 Phase 2），與既有的 Interaction 檢索
    （knowledge_bridge.run_knowledge_retrieval）完全獨立，互不影響。
    """
    module = load_tool_module("knowledge_retrieval")
    retrieve_ingredient_effects = getattr(module, "retrieve_ingredient_effects")
    return retrieve_ingredient_effects(ingredient_name=ingredient_name)


def run_registration_candidate_suggestion(heard_name: str | None) -> dict:
    """Answer-First, Compact UX Patch Task L：語音 registration_query STT
    誤聽候選建議，見 knowledge_retrieval_service.suggest_registration_candidate()。
    """
    module = load_tool_module("knowledge_retrieval")
    suggest_registration_candidate = getattr(module, "suggest_registration_candidate")
    return suggest_registration_candidate(heard_name=heard_name)


def run_profile_relevant_interaction_lookup(subjects: list[str], profile_items: list[str]) -> list[dict]:
    """LINE 個人化安全設定檔專用：查詢本次產品／成分與使用者設定檔中既有項目
    之間的已知交互作用，供個人化提醒使用。"""
    module = load_tool_module("knowledge_retrieval")
    find_profile_relevant_interactions = getattr(module, "find_profile_relevant_interactions")
    return find_profile_relevant_interactions(subjects=subjects, profile_items=profile_items)
