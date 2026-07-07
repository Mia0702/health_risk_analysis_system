from __future__ import annotations


def _deduplicate_strings(values: list[str]) -> list[str]:
    seen = set()
    ordered: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered


def _extract_entities(extracted_information: dict) -> dict:
    entities = extracted_information.get("entities", {}) or {}
    return {
        "products": entities.get("products", []),
        "ingredients": entities.get("ingredients", []),
        "brands": entities.get("brands", []),
        "organizations": entities.get("organizations", []),
        "diseases_or_conditions": entities.get("diseases_or_conditions", []),
        "body_parts_or_functions": entities.get("body_parts_or_functions", []),
        "target_groups": entities.get("target_groups", []),
    }


def merge_link_text_and_image_semantics(
    link_text_semantic_result: dict,
    embedded_image_semantic_results: list[dict],
) -> dict:
    combined_entities = {
        "products": [],
        "ingredients": [],
        "brands": [],
        "organizations": [],
        "diseases_or_conditions": [],
        "body_parts_or_functions": [],
        "target_groups": [],
    }

    def append_entities(source_entities: dict) -> None:
        for key, values in source_entities.items():
            combined_entities[key].extend(values or [])

    link_info = link_text_semantic_result.get("extracted_information", {})
    append_entities(_extract_entities(link_info))

    combined_claims: list[dict] = []
    combined_evidence_mentions: list[dict] = []
    combined_label_information: list[dict] = []

    claims = link_info.get("claims", []) or []
    for claim in claims:
        combined_claims.append({"source": "link_text", "claim": claim})

    for evidence in link_info.get("evidence_mentions", []) or []:
        combined_evidence_mentions.append(
            {"source": "link_text", "evidence": evidence}
        )

    label_information = link_info.get("label_information")
    if label_information is not None:
        combined_label_information.append(
            {"source": "link_text", "label_information": label_information}
        )

    for image_result in embedded_image_semantic_results:
        image_url = image_result.get("source_image", {}).get("image_url")
        semantic_stage = image_result.get("semantic_extraction_stage", {}) or {}
        semantic_result = semantic_stage.get("semantic_result") or {}
        image_extracted = semantic_result.get("extracted_information", {})
        append_entities(_extract_entities(image_extracted))

        for claim in image_extracted.get("claims", []) or []:
            combined_claims.append(
                {
                    "source": "embedded_image",
                    "image_url": image_url,
                    "claim": claim,
                }
            )

        for evidence in image_extracted.get("evidence_mentions", []) or []:
            combined_evidence_mentions.append(
                {
                    "source": "embedded_image",
                    "image_url": image_url,
                    "evidence": evidence,
                }
            )

        image_label_information = image_extracted.get("label_information")
        if image_label_information is not None:
            combined_label_information.append(
                {
                    "source": "embedded_image",
                    "image_url": image_url,
                    "label_information": image_label_information,
                }
            )

    for key, values in combined_entities.items():
        combined_entities[key] = _deduplicate_strings(values)

    return {
        "combined_entities": combined_entities,
        "combined_claims": combined_claims,
        "combined_evidence_mentions": combined_evidence_mentions,
        "combined_label_information": combined_label_information,
    }
