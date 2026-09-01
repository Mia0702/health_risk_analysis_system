from __future__ import annotations

from config.entity_aliases import ENTITY_ALIASES

# 過於籠統的類別詞，不是具體的成分／產品／藥物名稱。
# 若把這種詞拿去跟資料庫做部分比對（partial match／字串包含關係），
# 會誤配到完全不相關的具體項目，例如查詢「保健食品」時，
# 因為字串「保健食品」剛好包含在 CSV 裡的「納豆萃取保健食品」中，
# 就會被誤判成在問「納豆萃取保健食品」，生出一堆使用者從未提過的交互作用警示。
# 這類詞本身沒有辨識度，查詢前就要濾掉，而不是留給比對邏輯處理。
GENERIC_TERM_DENYLIST = {
    "保健食品", "健康食品", "食品", "產品", "營養品", "補充品", "保健品",
    "藥品", "藥物", "營養補充品", "食物", "食材",
}


def _filter_generic_terms(values: list[str]) -> list[str]:
    return [value for value in values if value not in GENERIC_TERM_DENYLIST]


# RA-2 Completion Pass Section 13：包裝完整原料表（label_information.
# ingredients）常包含賦形劑／載體／包衣／崩散劑／色素／香料／甜味劑等
# 「presentation-only」成分，這些不是使用者關心的活性成分，也幾乎不會是
# 已知交互作用資料庫收錄的比對標的——把它們也送進 interaction query 只會
# 污染 scope、增加誤配機率、拖慢查詢，讓交互作用結論可能被非核心原料
# 觸發。這裡是「類別」關鍵字，不是任何特定產品／品牌名稱，通用於所有
# 產品，不算 hardcode 驗收案例。
_EXCIPIENT_OR_PRESENTATION_INGREDIENT_TERMS = {
    "賦形劑", "載體", "包衣劑", "薄膜包衣", "腸溶衣", "崩散劑", "崩解劑",
    "潤滑劑", "抗結塊劑", "乳化劑", "安定劑", "穩定劑", "膠囊殼",
    "明膠膠囊殼", "植物膠囊殼", "明膠", "食用膠", "阿拉伯膠", "蟲膠",
    "微晶纖維素", "纖維素", "羥丙基甲基纖維素", "硬脂酸鎂", "二氧化矽",
    "二氧化鈦", "滑石粉", "麥芽糊精", "乳糖", "澱粉", "玉米澱粉",
    "馬鈴薯澱粉", "葡萄糖漿",
    "食用色素", "色素", "焦糖色素", "紅色六號", "黃色四號", "藍色一號",
    "食用香料", "天然香料", "人工香料", "香料", "香精",
    "甜味劑", "阿斯巴甜", "山梨糖醇", "蔗糖素", "甜菊糖", "赤藻糖醇",
    "純水", "食用水", "精製水",
    "excipient", "carrier", "coating", "colorant", "flavor", "flavoring",
    "sweetener", "binder", "filler", "magnesium stearate",
    "silicon dioxide", "titanium dioxide", "gelatin", "maltodextrin",
}

# 對「完全無法判斷是否為活性成分」的完整原料表 fallback，設一個保守上限
# ——寧可少量、bounded 地送出候選，也不要把上百項原料整份塞進查詢。
MAX_RAW_INGREDIENT_FALLBACK_TERMS = 8


def _is_likely_excipient_or_presentation_ingredient(term: str) -> bool:
    normalized = (term or "").strip().lower()
    return normalized in {t.lower() for t in _EXCIPIENT_OR_PRESENTATION_INGREDIENT_TERMS}


def _normalize_string_values(values: list) -> list[str]:
    cleaned: list[str] = []
    seen = set()
    for value in values or []:
        if value is None:
            continue
        item = str(value).strip()
        if not item:
            continue
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return cleaned


def _get_entity_list(extracted_information: dict, path: list[str]) -> list[str]:
    current = extracted_information
    for key in path:
        if not isinstance(current, dict):
            return []
        current = current.get(key, {})
    if isinstance(current, list):
        return current
    return []


def normalize_semantic_input(source: dict | None) -> dict:
    if not isinstance(source, dict):
        return {"entities": {}, "label_information": {}, "claims": [], "raw_text": ""}

    # claims／raw_text 只是原封不動透傳，不屬於這裡「攤平 entities／
    # label_information」的正規化邏輯，但呼叫端（retrieve_health_interactions）
    # 會把這裡的回傳值當成新的 extracted_information 繼續往下傳給
    # build_knowledge_query()，若在這裡遺失就會導致 claim_text／raw_text
    # 掃描永遠拿到空字串，讓 objects／interaction context 判定失真。
    passthrough_claims = source.get("claims") if isinstance(source.get("claims"), list) else []
    passthrough_raw_text = source.get("raw_text") if isinstance(source.get("raw_text"), str) else ""

    if "combined_entities" in source or "combined_label_information" in source:
        entities = source.get("combined_entities") or {}
        if not isinstance(entities, dict):
            entities = {}

        combined_label_information = source.get("combined_label_information") or []
        active_or_key: list[str] = []
        ingredients: list[str] = []

        if isinstance(combined_label_information, dict):
            label_info_items = [combined_label_information]
        elif isinstance(combined_label_information, list):
            label_info_items = combined_label_information
        else:
            label_info_items = []

        for item in label_info_items:
            if not isinstance(item, dict):
                continue
            label_info = item.get("label_information") if "label_information" in item else item
            if not isinstance(label_info, dict):
                continue
            active_or_key.extend(label_info.get("active_or_key_ingredients", []) or [])
            ingredients.extend(label_info.get("ingredients", []) or [])

        return {
            "entities": entities,
            "label_information": {
                "active_or_key_ingredients": active_or_key,
                "ingredients": ingredients,
            },
            "claims": passthrough_claims,
            "raw_text": passthrough_raw_text,
        }

    return {
        "entities": source.get("entities") or {},
        "label_information": source.get("label_information") or {},
        "claims": passthrough_claims,
        "raw_text": passthrough_raw_text,
    }


def _extract_claim_texts(extracted_information: dict) -> list[str]:
    """從宣稱內容（claim_text／claimed_effect）取出原始文字，供比對藥物／食物／
    保健品類別用。目前語意萃取的 Entities schema 沒有 drugs/foods/supplements
    欄位，永遠是空清單，使用者實際提到的藥物（例如「抗凝血藥」）只會出現在
    宣稱文字裡，不會出現在結構化的 entities 裡。
    """
    if not isinstance(extracted_information, dict):
        return []

    raw_claims = extracted_information.get("claims")
    if not isinstance(raw_claims, list):
        raw_claims = extracted_information.get("combined_claims")
    if not isinstance(raw_claims, list):
        return []

    texts: list[str] = []
    for item in raw_claims:
        if not isinstance(item, dict):
            continue
        claim = item.get("claim", item) if "claim" in item else item
        if not isinstance(claim, dict):
            continue
        for key in ("claim_text", "claimed_effect"):
            value = claim.get(key)
            if isinstance(value, str) and value.strip():
                texts.append(value)
    return texts


def _extract_raw_text(extracted_information: dict) -> str:
    """取出這次輸入的原始文字（文字訊息原文／OCR 辨識文字／語音逐字稿），
    供 interaction context 判定使用。三種輸入共用同一個欄位（raw_text），
    由 knowledge_bridge.normalize_semantic_input_for_knowledge() 從既有的
    semantic_result.raw_content.text 帶過來，這裡不重新建立平行欄位。
    """
    if not isinstance(extracted_information, dict):
        return ""
    value = extracted_information.get("raw_text")
    return value.strip() if isinstance(value, str) else ""


def _find_object_terms_in_texts(texts: list[str], exclude: set[str]) -> list[str]:
    """在宣稱文字裡比對 entity_aliases 已知的藥物／食物／保健品類別詞彙，
    排除已經被當作查詢成分（subjects）的詞彙，避免同一個詞同時出現在
    subjects 與 objects（自己跟自己比對）。
    """
    lowered_texts = [text.lower() for text in texts]
    found: list[str] = []
    for canonical, aliases in ENTITY_ALIASES.items():
        if canonical in exclude:
            continue
        for alias in aliases:
            if not alias:
                continue
            alias_lower = alias.lower()
            if any(alias_lower in text for text in lowered_texts):
                found.append(canonical)
                break
    return found


def build_knowledge_query(extracted_information: dict) -> dict:
    semantic_input = normalize_semantic_input(extracted_information)
    label_info = semantic_input.get("label_information") or {}
    entities = semantic_input.get("entities") or {}

    # RA-2 Completion Pass Section 13：Interaction Query Term Contract。
    # subjects 只能由「有辨識度的具體證據」組成，優先順序：
    #   A. label_information.active_or_key_ingredients（GPT 已經標記為
    #      主要／關鍵成分的 curated 清單）
    #   B/C. entities.ingredients／entities.products（使用者訊息或語意
    #      萃取明確指出的具體標的）
    # label_information.ingredients 是包裝「完整原料表」，可能有上百項
    # 賦形劑／載體／色素／香料等 presentation-only 成分，不能無條件全部
    # 塞進查詢——只有在完全沒有任何 curated signal 時，才把它當成
    # bounded fallback（見下方），且要先濾掉常見的 presentation-only
    # 類別詞、並設防禦性上限，不能整份塞入。
    curated_subjects = []
    curated_subjects.extend(_get_entity_list(label_info, ["active_or_key_ingredients"]))
    curated_subjects.extend(_get_entity_list(entities, ["ingredients"]))
    curated_subjects.extend(_get_entity_list(entities, ["products"]))
    subjects = _filter_generic_terms(_normalize_string_values(curated_subjects))

    raw_label_ingredients = _normalize_string_values(_get_entity_list(label_info, ["ingredients"]))
    excluded_excipient_terms: list[str] = []
    excluded_bounded_terms: list[str] = []
    if not subjects and raw_label_ingredients:
        # 完全沒有任何 curated signal 可用時，才 fallback 到完整原料表——
        # 先排除明顯的 presentation-only 類別詞，再取前
        # MAX_RAW_INGREDIENT_FALLBACK_TERMS 項，寧可少量、bounded，也不要
        # 把整份原料表當成查詢標的。
        filtered_raw = []
        for term in raw_label_ingredients:
            if _is_likely_excipient_or_presentation_ingredient(term):
                excluded_excipient_terms.append(term)
            else:
                filtered_raw.append(term)
        filtered_raw = _filter_generic_terms(filtered_raw)
        subjects = filtered_raw[:MAX_RAW_INGREDIENT_FALLBACK_TERMS]
        excluded_bounded_terms = filtered_raw[MAX_RAW_INGREDIENT_FALLBACK_TERMS:]
    elif raw_label_ingredients:
        # 已經有 curated signal 時，完整原料表完全不使用——這裡只是為了
        # coverage metadata 誠實記錄「這些原料本次沒有被拿去查詢」，不影響
        # subjects 本身。
        excluded_bounded_terms = [term for term in raw_label_ingredients if term not in subjects]

    objects = []
    objects.extend(_get_entity_list(entities, ["drugs"]))
    objects.extend(_get_entity_list(entities, ["foods"]))
    objects.extend(_get_entity_list(entities, ["supplements"]))
    objects = _filter_generic_terms(_normalize_string_values(objects))

    # entities.drugs/foods/supplements 目前永遠是空清單（schema 沒有對應欄位），
    # 這裡再從宣稱文字比對既有的藥物／食物／保健品類別詞彙表，確保使用者實際
    # 提到的藥物（例如「抗凝血藥」）有機會被當成查詢的 object，讓交互作用比對
    # 不會因為 objects 永遠是空的，而退化成只憑成分（subjects）就宣稱有交互作用。
    #
    # 除了宣稱文字，也一併掃描這次輸入的原始文字（raw_text）：使用者的問句
    # （例如「魚油和紅麴可以一起吃嗎」）通常不會被語意萃取判斷成一句「宣稱」，
    # claim_texts 會是空的，若只看 claim_texts，objects 會漏掉使用者實際提到
    # 的藥物／食物／保健品類別。
    raw_text = _extract_raw_text(extracted_information)
    claim_texts = _extract_claim_texts(extracted_information)
    object_scan_texts = list(claim_texts)
    if raw_text:
        object_scan_texts.append(raw_text)
    if object_scan_texts:
        for term in _find_object_terms_in_texts(object_scan_texts, exclude=set(subjects)):
            if term not in objects:
                objects.append(term)

    # RA-2 Completion Pass Section 8：coverage metadata——誠實記錄這次
    # 查詢實際檢查了哪些詞、哪些原料因為 presentation-only（賦形劑等）被
    # 排除、哪些因為 bounded fallback 上限被排除，供呼叫端在「查無交互
    # 作用」時能誠實說明「已針對可辨識的主要成分比對，不代表所有原料都
    # 已被完整評估」，而不是暗示「全部成分都檢查過」。
    return {
        "subjects": subjects,
        "objects": objects,
        "raw_text": raw_text,
        "predicates": [
            "Contraindication_Drug",
            "Contraindication_Food",
            "Contraindication_Supplement",
        ],
        "interaction_terms_checked": list(subjects),
        "interaction_terms_excluded_excipient": excluded_excipient_terms,
        "interaction_terms_excluded_bounded": excluded_bounded_terms,
    }
