from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

try:
    from .app_config import KNOWLEDGE_ADAPTER
    from .researcher_agent import _run_pipeline
except ImportError:
    from app_config import KNOWLEDGE_ADAPTER
    from researcher_agent import _run_pipeline


MERGED_ENTITY_FIELDS = (
    "product_name",
    "brand",
    "company_name",
    "certificate_no",
    "ingredients",
    "approved_claim",
    "warnings",
    "notices",
)

CONFLICT_MESSAGES = {
    "certificate_no": "不同圖片辨識出不同許可證字號，請確認是否為同一產品。",
    "product_name": "不同圖片辨識出不同產品名稱，請確認是否為同一產品。",
}


def _default_image_analyzer(image_path: str) -> dict:
    # This runs Image Tool + semantic extraction only. Knowledge retrieval and
    # report generation remain deferred until all session inputs are combined.
    return _run_pipeline(
        input_type="image",
        image_path=image_path,
        include_knowledge_retrieval=False,
        include_claim_detection=False,
        save_outputs=False,
    )


def _default_auxiliary_analyzer(input_type: str, value: str) -> dict:
    kwargs = {"audio_path" if input_type == "speech" else "url": value}
    return _run_pipeline(
        input_type=input_type,
        include_link_images=input_type == "link",
        include_knowledge_retrieval=False,
        include_claim_detection=False,
        save_outputs=False,
        **kwargs,
    )


def _default_combined_analyzer(text: str, intent_type: str) -> dict:
    return _run_pipeline(
        input_type="text",
        text=text,
        include_knowledge_retrieval=intent_type == "interaction_query",
        include_claim_detection=intent_type == "claim_analysis",
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )


def _default_product_query(**kwargs) -> dict:
    from knowledge_retrieval.src.health_food_product_query import query_health_food_product

    return query_health_food_product(adapter=KNOWLEDGE_ADAPTER, max_results=20, **kwargs)


# Module-level dependencies are intentional: tests/local tooling can mock all
# network/AI boundaries without calling LINE or OpenAI.
IMAGE_ANALYZER: Callable[[str], dict] = _default_image_analyzer
AUXILIARY_ANALYZER: Callable[[str, str], dict] = _default_auxiliary_analyzer
COMBINED_ANALYZER: Callable[[str, str], dict] = _default_combined_analyzer
PRODUCT_QUERY: Callable[..., dict] = _default_product_query


def _dedupe(values: list[Any]) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value is None:
            continue
        candidates = value if isinstance(value, (list, tuple, set)) else [value]
        for candidate in candidates:
            text = str(candidate).strip()
            key = re.sub(r"\s+", "", text).casefold()
            if text and key not in seen:
                seen.add(key)
                output.append(text)
    return output


def _semantic_data(result: dict) -> dict:
    direct = result.get("entities")
    if isinstance(direct, dict):
        return {"entities": direct, "label_information": direct}
    combined = result.get("combined_semantic_result")
    if isinstance(combined, dict):
        return combined.get("extracted_information", combined)
    semantic = (result.get("semantic_extraction_stage") or {}).get("semantic_result") or {}
    return semantic.get("extracted_information", semantic)


def _ocr_text(result: dict) -> str:
    for candidate in (
        result.get("ocr_text"),
        (result.get("ocr_result") or {}).get("text"),
        (result.get("original_input") or {}).get("ocr_text"),
        ((result.get("image_tool_stage") or {}).get("result") or {}).get("ocr_result", {}).get("text"),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    semantic = (result.get("semantic_extraction_stage") or {}).get("semantic_result") or {}
    raw = semantic.get("raw_content") or {}
    return str(raw.get("text") or "").strip()


def _certificate_numbers(text: str) -> list[str]:
    patterns = (
        r"(?:衛署|衛部)健食字第?\s*[A-Za-z]?\d{3,8}\s*號?",
        r"(?:許可證|核准|登記)(?:字號|號碼)?\s*[:：]?\s*([A-Za-z]{0,4}[- ]?\d{4,10})",
    )
    matches: list[str] = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            matches.append(match.group(1) if match.lastindex else match.group(0))
    return _dedupe(matches)


def _entities_from_result(result: dict, ocr_text: str) -> dict:
    data = _semantic_data(result)
    label = data.get("label_information") or {}
    entities = data.get("entities") or {}
    claims = data.get("claims") or []
    direct = result.get("entities") if isinstance(result.get("entities"), dict) else {}

    approved_claims = direct.get("approved_claim") or direct.get("approved_claims") or []
    if not approved_claims:
        approved_claims = [
            item.get("claim_text") for item in claims
            if isinstance(item, dict) and item.get("claim_text")
        ]
    direct_certificates = _dedupe([
        direct.get("certificate_no"), direct.get("certificate_numbers")
    ])

    return {
        "product_name": _dedupe([
            direct.get("product_name"), label.get("product_name"), entities.get("products")
        ]),
        "brand": _dedupe([
            direct.get("brand"), direct.get("brand_name"), label.get("brand_name"), entities.get("brands")
        ]),
        "company_name": _dedupe([
            direct.get("company_name"), label.get("manufacturer"), entities.get("organizations")
        ]),
        "certificate_no": direct_certificates or _certificate_numbers(ocr_text),
        "ingredients": _dedupe([
            direct.get("ingredients"), label.get("ingredients"),
            label.get("active_or_key_ingredients"), entities.get("ingredients")
        ]),
        "approved_claim": _dedupe([approved_claims]),
        "warnings": _dedupe([direct.get("warnings"), label.get("warnings")]),
        "notices": _dedupe([direct.get("notices"), label.get("notices")]),
    }


def _merge_image_entities(image_results: list[dict]) -> tuple[dict, list[dict]]:
    merged = {
        field: _dedupe([
            item.get("entities", {}).get(field, []) for item in image_results
        ])
        for field in MERGED_ENTITY_FIELDS
    }
    conflicts = []
    for field, message in CONFLICT_MESSAGES.items():
        if len(merged[field]) > 1:
            conflicts.append({"field": field, "values": merged[field], "message": message})
    return merged, conflicts


def _dedupe_ocr_by_line(image_results: list[dict]) -> str:
    seen: set[str] = set()
    sections: list[str] = []
    for item in image_results:
        unique_lines = []
        for line in str(item.get("ocr_text") or "").splitlines():
            line = line.strip()
            key = re.sub(r"\s+", "", line).casefold()
            if line and key not in seen:
                seen.add(key)
                unique_lines.append(line)
        content = "\n".join(unique_lines) or "（未辨識出文字）"
        sections.append(f"[圖片 {item['image_index']}]\n{content}")
    return "\n\n".join(sections)


def determine_intent(user_question: str, merged_entities: dict, combined_image_text: str) -> dict:
    question = str(user_question or "").strip()
    source = question or combined_image_text
    keyword_groups = (
        ("interaction_query", ("交互作用", "一起吃", "併用", "藥物", "衝突")),
        ("registration_query", ("登記", "核准", "許可證", "合法", "食藥署", "查驗登記")),
        ("claim_analysis", ("宣稱", "廣告", "療效", "誇大", "違規")),
        ("ingredient_effect_query", ("成分", "功效", "作用", "劑量")),
    )
    intent = next(
        (name for name, keywords in keyword_groups if any(word in source for word in keywords)),
        None,
    )
    if intent is None:
        if not question and merged_entities.get("certificate_no"):
            intent = "registration_query"
        elif not question and merged_entities.get("approved_claim"):
            intent = "claim_analysis"
        else:
            intent = "product_query"
    return {
        "intent_type": intent,
        "confidence": 0.95 if question else 0.65,
        "query_subject": (merged_entities.get("product_name") or [""])[0],
        "query_objects": [],
        "matched_keywords": [],
        "display_flags": {
            "show_registration": intent == "registration_query",
            "show_interactions": intent == "interaction_query",
            "show_claim_analysis": intent == "claim_analysis",
            "show_sources": True,
        },
    }


def _registration_query(merged: dict) -> tuple[dict | None, dict]:
    certificates = merged.get("certificate_no") or []
    products = merged.get("product_name") or []
    brands = merged.get("brand") or []
    if len(certificates) > 1:
        results = [PRODUCT_QUERY(certificate_no=value) for value in certificates]
        combined_products = []
        seen = set()
        for result in results:
            for item in result.get("products") or []:
                key = (item.get("certificate_no"), item.get("product_name"))
                if key not in seen:
                    seen.add(key)
                    combined_products.append(item)
        return {"certificate_no": certificates}, {
            "status": "success",
            "product_query_status": "found" if combined_products else "not_found",
            "query": {"certificate_no": certificates},
            "products": combined_products,
            "purchasable_candidates": [
                item for item in combined_products if item.get("certificate_validity") == "valid"
            ],
            "individual_results": results,
        }
    if certificates:
        query = {"certificate_no": certificates[0]}
    elif products:
        query = {"product_name": products[0]}
    else:
        return None, {"status": "not_found", "products": [], "query": {}}
    result = PRODUCT_QUERY(**query)
    if not certificates and products and brands and not (result.get("products") or []):
        partial_query = {"product_name": products[0], "company_name": brands[0]}
        return partial_query, PRODUCT_QUERY(**partial_query)
    return query, result


def _text_from_auxiliary(result: dict) -> str:
    original = result.get("original_input") or {}
    for key in ("transcript", "text", "url"):
        value = original.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    semantic = (result.get("semantic_extraction_stage") or {}).get("semantic_result") or {}
    return str((semantic.get("raw_content") or {}).get("text") or "").strip()


def analyze_session(session: dict) -> dict:
    if not isinstance(session, dict):
        raise TypeError("session must be a dict")
    if not any(session.get(key) for key in ("texts", "images", "audio", "links")):
        raise ValueError("Session must contain at least one input.")

    image_results = []
    for index, image in enumerate(session.get("images") or [], start=1):
        path = str(image.get("local_path") or "")
        raw_result = IMAGE_ANALYZER(path)
        ocr_text = _ocr_text(raw_result)
        image_results.append({
            "image_index": index,
            "file_path": path,
            "ocr_text": ocr_text,
            "entities": _entities_from_result(raw_result, ocr_text),
        })

    merged_entities, conflicts = _merge_image_entities(image_results)
    combined_image_text = _dedupe_ocr_by_line(image_results)
    user_question = "\n".join(_dedupe(session.get("texts") or []))

    auxiliary_sections = []
    for index, audio in enumerate(session.get("audio") or [], start=1):
        result = AUXILIARY_ANALYZER("speech", str(audio.get("local_path") or ""))
        auxiliary_sections.append(f"[語音 {index}]\n{_text_from_auxiliary(result)}")
    for index, link in enumerate(session.get("links") or [], start=1):
        result = AUXILIARY_ANALYZER("link", str(link))
        auxiliary_sections.append(f"[連結 {index}]\n{_text_from_auxiliary(result)}")

    parts = [part for part in [combined_image_text, *auxiliary_sections] if part]
    if user_question:
        parts.append(f"[使用者問題]\n{user_question}")
    combined_input = "\n\n".join(parts)

    intent = determine_intent(user_question, merged_entities, combined_image_text)
    pipeline_result = COMBINED_ANALYZER(combined_input, intent["intent_type"])
    pipeline_result["intent_stage"] = {"status": "success", "result": intent}

    registration_query_used = None
    if intent["intent_type"] == "registration_query":
        registration_query_used, product_result = _registration_query(merged_entities)
        pipeline_result["product_query_stage"] = {"status": "success", "result": product_result}

    pipeline_result["multi_input_stage"] = {
        "session_id": session.get("session_id"),
        "image_results": image_results,
        "combined_image_text": combined_image_text,
        "user_question": user_question,
        "combined_input_text": combined_input,
        "merged_entities": merged_entities,
        "input_conflicts": conflicts,
        "registration_query_used": registration_query_used,
    }
    pipeline_result["input_conflicts"] = conflicts
    return pipeline_result
