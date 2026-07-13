from __future__ import annotations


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


def build_knowledge_query(extracted_information: dict) -> dict:
    semantic_input = normalize_semantic_input(extracted_information)
    label_info = semantic_input.get("label_information") or {}
    entities = semantic_input.get("entities") or {}

    subjects = []
    subjects.extend(_get_entity_list(label_info, ["active_or_key_ingredients"]))
    subjects.extend(_get_entity_list(label_info, ["ingredients"]))
    subjects.extend(_get_entity_list(entities, ["ingredients"]))
    subjects.extend(_get_entity_list(entities, ["products"]))

    objects = []
    objects.extend(_get_entity_list(entities, ["drugs"]))
    objects.extend(_get_entity_list(entities, ["foods"]))
    objects.extend(_get_entity_list(entities, ["supplements"]))

    return {
        "subjects": _normalize_string_values(subjects),
        "objects": _normalize_string_values(objects),
        "interaction_query_mode": "specific_pair" if subjects and objects else "open_ended",
        "predicates": [
            "Contraindication_Drug",
            "Contraindication_Food",
            "Contraindication_Supplement",
        ],
    }
