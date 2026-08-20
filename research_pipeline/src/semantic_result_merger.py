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
        link_entities = _extract_entities(link_info)
        combined_label_information.append(
            {
                "source": "link_text",
                "label_information": label_information,
                # Professor Release A3.1 Task 4/6：source-aware target-product
                # merge 需要知道「這個來源自己辨識到哪些產品／品牌」，才能判斷
                # embedded image 是不是在講同一個產品，不能只看已經被全部來源
                # union 過的 combined_entities（那樣會失去來源邊界）。這裡只
                # 額外帶出 products／brands 兩個欄位（不是完整 entities），
                # 純附加，不影響既有只讀 label_information 的呼叫端（例如
                # product_retrieval_bridge.py::_label_information_from_source()）。
                "products": link_entities.get("products") or [],
                "brands": link_entities.get("brands") or [],
            }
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
            image_entities = _extract_entities(image_extracted)
            combined_label_information.append(
                {
                    "source": "embedded_image",
                    "image_url": image_url,
                    "label_information": image_label_information,
                    # 同上，這張圖自己辨識到的 products／brands（純附加欄位）。
                    "products": image_entities.get("products") or [],
                    "brands": image_entities.get("brands") or [],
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
