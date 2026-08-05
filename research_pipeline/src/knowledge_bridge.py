from __future__ import annotations

from src.tool_importer import load_tool_function


def normalize_semantic_input_for_knowledge(semantic_result: dict) -> dict:
    if not isinstance(semantic_result, dict):
        return {
            "entities": {
                "products": [],
                "ingredients": [],
                "drugs": [],
                "foods": [],
                "supplements": [],
                "diseases_or_conditions": [],
            },
            "label_information": {
                "ingredients": [],
                "active_or_key_ingredients": [],
            },
            "claims": [],
            "raw_text": "",
        }

    # raw_text：這次輸入的原始文字（文字訊息原文／OCR 辨識文字／語音逐字稿），
    # 沿用既有的 semantic_result.raw_content.text 欄位（語意萃取一定會填），
    # 供 interaction context 判定使用，不建立新的平行欄位。必須在下面
    # 覆寫 source 之前先取出，因為 raw_content 是 semantic_result 最上層的
    # 欄位，跟 extracted_information 平行，覆寫後就讀不到了。
    raw_content = semantic_result.get("raw_content")
    raw_text = raw_content.get("text", "") if isinstance(raw_content, dict) else ""
    if not isinstance(raw_text, str):
        raw_text = ""

    source = semantic_result.get("extracted_information") if "extracted_information" in semantic_result else semantic_result
    if not isinstance(source, dict):
        source = {}

    entities = {
        "products": [],
        "ingredients": [],
        "drugs": [],
        "foods": [],
        "supplements": [],
        "diseases_or_conditions": [],
    }
    label_information = {
        "ingredients": [],
        "active_or_key_ingredients": [],
    }
    claims = []

    if "combined_entities" in source:
        combined_entities = source.get("combined_entities") or {}
        if isinstance(combined_entities, dict):
            entities["products"] = _normalize_list(combined_entities.get("products"))
            entities["ingredients"] = _normalize_list(combined_entities.get("ingredients"))
            entities["drugs"] = _normalize_list(combined_entities.get("drugs"))
            entities["foods"] = _normalize_list(combined_entities.get("foods"))
            entities["supplements"] = _normalize_list(combined_entities.get("supplements"))
            entities["diseases_or_conditions"] = _normalize_list(combined_entities.get("diseases_or_conditions"))
    else:
        raw_entities = source.get("entities") or {}
        if isinstance(raw_entities, dict):
            for key in entities:
                entities[key] = _normalize_list(raw_entities.get(key))

    raw_label_info = source.get("label_information") or {}
    if isinstance(raw_label_info, dict):
        label_information["ingredients"] = _normalize_list(raw_label_info.get("ingredients"))
        label_information["active_or_key_ingredients"] = _normalize_list(
            raw_label_info.get("active_or_key_ingredients")
        )
    elif isinstance(raw_label_info, list):
        for item in raw_label_info:
            if not isinstance(item, dict):
                continue
            candidate = item.get("label_information") if "label_information" in item else item
            if not isinstance(candidate, dict):
                continue
            label_information["ingredients"].extend(_normalize_list(candidate.get("ingredients")))
            label_information["active_or_key_ingredients"].extend(
                _normalize_list(candidate.get("active_or_key_ingredients"))
            )

    if "combined_label_information" in source:
        combined_label_information = source.get("combined_label_information") or []
        if isinstance(combined_label_information, dict):
            combined_label_information = [combined_label_information]
        if isinstance(combined_label_information, list):
            for item in combined_label_information:
                if not isinstance(item, dict):
                    continue
                label_info = item.get("label_information") if "label_information" in item else item
                if not isinstance(label_info, dict):
                    continue
                label_information["ingredients"].extend(_normalize_list(label_info.get("ingredients")))
                label_information["active_or_key_ingredients"].extend(
                    _normalize_list(label_info.get("active_or_key_ingredients"))
                )

    if "claims" in source and isinstance(source["claims"], list):
        claims = [claim for claim in source["claims"] if claim is not None]
    elif "combined_claims" in source and isinstance(source["combined_claims"], list):
        claims = [claim for claim in source["combined_claims"] if isinstance(claim, dict)]

    return {
        "entities": {
            "products": _dedupe(entities["products"]),
            "ingredients": _dedupe(entities["ingredients"]),
            "drugs": _dedupe(entities["drugs"]),
            "foods": _dedupe(entities["foods"]),
            "supplements": _dedupe(entities["supplements"]),
            "diseases_or_conditions": _dedupe(entities["diseases_or_conditions"]),
        },
        "label_information": {
            "ingredients": _dedupe(label_information["ingredients"]),
            "active_or_key_ingredients": _dedupe(
                label_information["active_or_key_ingredients"]
            ),
        },
        "claims": claims,
        "raw_text": raw_text,
    }


def _normalize_list(values: list | tuple | None) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    normalized: list[str] = []
    for value in values:
        if value is None:
            continue
        item = str(value).strip()
        if not item:
            continue
        if item not in normalized:
            normalized.append(item)
    return normalized


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    unique: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def run_knowledge_retrieval(semantic_input: dict, save_outputs: bool = True) -> dict:
    retrieve_health_interactions = load_tool_function("knowledge_retrieval")
    normalized_input = normalize_semantic_input_for_knowledge(semantic_input)
    return retrieve_health_interactions(
        extracted_information=normalized_input,
        adapter_name="local_csv",
        save_outputs=save_outputs,
    )
