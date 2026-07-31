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
        return {"entities": {}, "label_information": {}}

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
        }

    return {
        "entities": source.get("entities") or {},
        "label_information": source.get("label_information") or {},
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

    subjects = []
    subjects.extend(_get_entity_list(label_info, ["active_or_key_ingredients"]))
    subjects.extend(_get_entity_list(label_info, ["ingredients"]))
    subjects.extend(_get_entity_list(entities, ["ingredients"]))
    subjects.extend(_get_entity_list(entities, ["products"]))
    subjects = _filter_generic_terms(_normalize_string_values(subjects))

    objects = []
    objects.extend(_get_entity_list(entities, ["drugs"]))
    objects.extend(_get_entity_list(entities, ["foods"]))
    objects.extend(_get_entity_list(entities, ["supplements"]))
    objects = _filter_generic_terms(_normalize_string_values(objects))

    # entities.drugs/foods/supplements 目前永遠是空清單（schema 沒有對應欄位），
    # 這裡再從宣稱文字比對既有的藥物／食物／保健品類別詞彙表，確保使用者實際
    # 提到的藥物（例如「抗凝血藥」）有機會被當成查詢的 object，讓交互作用比對
    # 不會因為 objects 永遠是空的，而退化成只憑成分（subjects）就宣稱有交互作用。
    claim_texts = _extract_claim_texts(extracted_information)
    if claim_texts:
        for term in _find_object_terms_in_texts(claim_texts, exclude=set(subjects)):
            if term not in objects:
                objects.append(term)

    return {
        "subjects": subjects,
        "objects": objects,
        "predicates": [
            "Contraindication_Drug",
            "Contraindication_Food",
            "Contraindication_Supplement",
        ],
    }
