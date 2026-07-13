from __future__ import annotations

from typing import Any

from knowledge_retrieval.src.source_aggregator import collect_used_sources
from knowledge_retrieval.src.source_resolver import resolve_sources
from knowledge_retrieval.src.interaction_result_selector import select_best_interaction_results

HIGH_KEYWORDS = [
    "cure",
    "treat",
    "reverse disease",
    "guaranteed",
    "100%",
    "miracle",
]

MEDIUM_KEYWORDS = [
    "boost immunity",
    "detox",
    "clinically proven",
    "doctor recommended",
    "scientific breakthrough",
]

HIGH_RISK_FLAGS = {
    "medical_treatment_claim",
    "absolute_effect_claim",
}

MEDIUM_RISK_FLAGS = {
    "vague_scientific_claim",
    "unsupported_certainty",
    "celebrity_or_expert_authority_claim",
}

RISK_FLAG_DESCRIPTIONS = {
    "medical_treatment_claim": "涉及治療、治癒或預防疾病的宣稱，需要醫療與法規證據支持。",
    "absolute_effect_claim": "使用絕對化效果用語，可能過度強化效果或保證程度。",
    "vague_scientific_claim": "使用科學化用語但缺少具體佐證，建議進一步查證。",
    "unsupported_certainty": "內容呈現過高確定性，應確認是否有可靠來源支持。",
    "celebrity_or_expert_authority_claim": "內容可能依賴名人、專家或權威背書，而非具體證據。",
}

DISCLAIMER = "知識檢索資料有限，結果僅供初步風險篩檢，不構成醫療建議，也不能證明輸入內容安全。"


def _normalize_flags(flags: Any) -> list[str]:
    if flags is None:
        return []
    if isinstance(flags, str):
        return [flags]
    if isinstance(flags, (list, tuple, set)):
        return [str(item) for item in flags if item]
    return [str(flags)]


def _extract_claim_text(claim: dict) -> str:
    if not isinstance(claim, dict):
        return str(claim)
    for key in ("claim_text", "text", "summary", "title", "claim"):
        value = claim.get(key)
        if value:
            return str(value)
    return str(claim)


def _collect_claims(semantic_data: dict) -> list[dict]:
    if not isinstance(semantic_data, dict):
        return []

    if "combined_claims" in semantic_data:
        claims = []
        for item in semantic_data.get("combined_claims", []):
            if isinstance(item, dict):
                claim = item.get("claim", item)
                if isinstance(claim, dict):
                    claims.append(claim)
        return claims

    if "claims" in semantic_data and isinstance(semantic_data["claims"], list):
        return [claim for claim in semantic_data["claims"] if isinstance(claim, dict)]

    return []


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def _text_contains_keyword(text: str, keywords: list[str]) -> list[str]:
    if not text:
        return []
    text_lower = text.lower()
    return [keyword for keyword in keywords if keyword.lower() in text_lower]


def _extract_original_text(pipeline_result: dict) -> str:
    original_input = pipeline_result.get("original_input", {})
    if isinstance(original_input, dict):
        for key in ("text", "url"):
            value = original_input.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _extract_input_type(pipeline_result: dict) -> str:
    pipeline = pipeline_result.get("pipeline", {})
    if isinstance(pipeline, dict):
        input_type = pipeline.get("input_type")
        if isinstance(input_type, str) and input_type.strip():
            return input_type.strip()
    return "unknown"


def _build_risk_summary(risk_level: str) -> str:
    if risk_level == "high":
        return "偵測到可能涉及疾病治療、誇大效果或食藥交互作用的內容，風險較高。"
    if risk_level == "medium":
        return "偵測到部分可疑宣稱或需要進一步查證的內容。"
    if risk_level == "low":
        return "目前未偵測到明顯高風險內容，但仍建議搭配可靠來源確認。"
    return "目前資訊不足，無法完整判斷風險。"


def _has_short_text_claim(text: str) -> bool:
    return bool(
        text
        and len(text.strip()) <= 120
        and not text.lower().startswith(("http://", "https://"))
    )


def _extract_knowledge_stage(pipeline_result: dict) -> dict:
    return pipeline_result.get("knowledge_retrieval_stage", {}) or {}


def _extract_claim_detection_stage(pipeline_result: dict) -> dict:
    return pipeline_result.get("claim_detection_stage", {}) or {}


def _extract_product_results(knowledge_stage: dict) -> list[dict]:
    def find(value):
        if isinstance(value, dict):
            if isinstance(value.get("purchasable_candidates"), list):
                return value["purchasable_candidates"]
            if isinstance(value.get("products"), list):
                return value["products"]
            for child in value.values():
                found = find(child)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = find(child)
                if found is not None:
                    return found
        return None
    return find(knowledge_stage.get("result") or {}) or []


def _severity_rank(value: str) -> int:
    return {"high": 3, "medium": 2, "low": 1, "unknown": 0}.get(value, 0)


def _max_risk_level(base: str, knowledge: str) -> str:
    ranks = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
    return max((base, knowledge), key=lambda value: ranks.get(value, 0))


def _build_claim_keyword_warnings(claim_detection_stage: dict) -> list[dict]:
    result = claim_detection_stage.get("result") or {}
    raw = result.get("matches") if isinstance(result, dict) else []
    warnings = []

    if not isinstance(raw, list):
        return []

    for item in raw:
        if not isinstance(item, dict):
            continue
        risk_level = str(item.get("risk_level") or "unknown").lower()
        warnings.append(
            {
                "keyword": item.get("keyword", ""),
                "risk_level": risk_level if risk_level in {"high", "medium", "low"} else "unknown",
                "category": item.get("category", ""),
                "reason": item.get("reason", ""),
                "risk_weight": int(item.get("risk_weight") or 0),
            }
        )

    warnings.sort(
        key=lambda item: (
            -_severity_rank(item["risk_level"]),
            -item["risk_weight"],
            item.get("keyword", ""),
        )
    )
    return warnings


def _build_interaction_warnings(knowledge_stage: dict) -> list[dict]:
    result = knowledge_stage.get("result") or {}
    raw = result.get("interaction_results") if isinstance(result, dict) else []
    warnings = []

    if not isinstance(raw, list):
        return []

    for item in raw:
        if not isinstance(item, dict):
            continue
        severity = str(item.get("severity") or "unknown").lower()
        warnings.append(
            {
                "subject": item.get("subject", ""),
                "object": item.get("object", ""),
                "severity": severity if severity in {"high", "medium", "low"} else "unknown",
                "description": item.get("reason_mechanism") or item.get("description") or "",
                "symptoms": item.get("symptoms") or "",
                "recommendation": item.get("recommendation")
                or "若本身有疾病、正在服藥、孕期或準備手術，建議先諮詢醫師或藥師。",
            }
        )

    warnings.sort(
        key=lambda item: (
            -_severity_rank(item["severity"]),
            item.get("subject", ""),
            item.get("object", ""),
        )
    )
    return warnings[:3]


def _build_knowledge_status_description(knowledge_status: str) -> str:
    if knowledge_status == "not_found":
        return "目前知識庫未找到明確交互作用，但不代表一定安全。"
    if knowledge_status in {"failed", "unavailable"}:
        return "知識檢索暫時無法使用，本次結果僅依輸入內容進行初步分析。"
    if knowledge_status == "disabled":
        return "知識檢索未啟用。"
    return DISCLAIMER


def _extract_knowledge_source(knowledge_stage: dict) -> str:
    result = knowledge_stage.get("result") if isinstance(knowledge_stage, dict) else {}
    if not isinstance(result, dict):
        result = {}

    fallback = result.get("fallback") or knowledge_stage.get("fallback") or {}
    if isinstance(fallback, dict) and fallback.get("used"):
        return "local_csv_fallback"

    source = result.get("source") or {}
    adapter = source.get("adapter") if isinstance(source, dict) else None
    if adapter == "neo4j":
        return "neo4j"
    if adapter in {"local_csv", "local_csv_fallback"}:
        return adapter
    if knowledge_stage.get("enabled"):
        return "local_csv"
    return "disabled"


def _generate_legacy_report(pipeline_result: dict) -> dict:
    combined_semantic = pipeline_result.get("combined_semantic_result")
    if combined_semantic:
        semantic_source = combined_semantic
    else:
        semantic_source = (
            pipeline_result.get("semantic_extraction_stage", {})
            .get("semantic_result", {})
            .get("extracted_information", {})
        )

    knowledge_stage = _extract_knowledge_stage(pipeline_result)
    claim_detection_stage = _extract_claim_detection_stage(pipeline_result)
    interaction_warnings = _build_interaction_warnings(knowledge_stage)
    claim_keyword_warnings = _build_claim_keyword_warnings(claim_detection_stage)
    knowledge_status = knowledge_stage.get("status", "disabled")
    knowledge_disclaimer = _build_knowledge_status_description(knowledge_status)
    knowledge_source = _extract_knowledge_source(knowledge_stage)
    evidence_sources = collect_used_sources(pipeline_result)
    product_query_results = _extract_product_results(knowledge_stage)

    claims = _collect_claims(semantic_source)
    original_text = _extract_original_text(pipeline_result)
    all_flags = []
    claim_categories = []
    risk_signals = []
    risk_level = "unknown"
    matched_high_keywords = []
    matched_medium_keywords = []
    claim_texts = []

    for claim in claims:
        claim_category = claim.get("claim_category")
        if claim_category:
            claim_categories.append(str(claim_category))
        flags = _normalize_flags(claim.get("possible_red_flags"))
        all_flags.extend(flags)
        claim_text = _extract_claim_text(claim)
        claim_texts.append(claim_text)
        matched_high_keywords.extend(_text_contains_keyword(claim_text, HIGH_KEYWORDS))
        matched_medium_keywords.extend(_text_contains_keyword(claim_text, MEDIUM_KEYWORDS))

    if original_text:
        matched_high_keywords.extend(_text_contains_keyword(original_text, HIGH_KEYWORDS))
        matched_medium_keywords.extend(_text_contains_keyword(original_text, MEDIUM_KEYWORDS))

    matched_high_keywords = _dedupe(matched_high_keywords)
    matched_medium_keywords = [
        keyword for keyword in _dedupe(matched_medium_keywords) if keyword not in matched_high_keywords
    ]
    all_flags = _dedupe(all_flags)
    claim_categories = _dedupe(claim_categories)

    has_high_signal = (
        "disease_treatment" in claim_categories
        or bool(set(all_flags) & HIGH_RISK_FLAGS)
        or bool(matched_high_keywords)
    )
    has_medium_signal = (
        bool(set(all_flags) & MEDIUM_RISK_FLAGS)
        or any(category in claim_categories for category in ["health_benefit", "disease_prevention"])
        or bool(matched_medium_keywords)
    )

    if has_high_signal:
        risk_level = "high"
    elif has_medium_signal:
        risk_level = "medium"
    elif claims:
        risk_level = "low"

    knowledge_max_level = "unknown"
    if any(item["severity"] == "high" for item in interaction_warnings):
        knowledge_max_level = "high"
    elif any(item["severity"] == "medium" for item in interaction_warnings):
        knowledge_max_level = "medium"
    elif any(item["severity"] == "low" for item in interaction_warnings):
        knowledge_max_level = "low"

    final_risk_level = _max_risk_level(risk_level, knowledge_max_level)

    claim_keyword_max_level = "unknown"
    if any(item["risk_level"] == "high" for item in claim_keyword_warnings):
        claim_keyword_max_level = "high"
    elif any(item["risk_level"] == "medium" for item in claim_keyword_warnings):
        claim_keyword_max_level = "medium"
    elif any(item["risk_level"] == "low" for item in claim_keyword_warnings):
        claim_keyword_max_level = "low"

    if claim_keyword_max_level in {"high", "medium"}:
        final_risk_level = _max_risk_level(final_risk_level, claim_keyword_max_level)

    if "disease_treatment" in claim_categories:
        risk_signals.append("偵測到可能涉及疾病治療或疾病預防的宣稱。")
    if any(category in claim_categories for category in ["health_benefit", "disease_prevention"]):
        risk_signals.append("保健功效宣稱應搭配可靠來源查證。")

    for flag in all_flags:
        description = RISK_FLAG_DESCRIPTIONS.get(flag)
        if description:
            risk_signals.append(description)

    if matched_high_keywords:
        risk_signals.append(f"偵測到高風險用語：{', '.join(matched_high_keywords[:3])}。")
    if matched_medium_keywords:
        risk_signals.append(f"偵測到中度風險用語：{', '.join(matched_medium_keywords[:3])}。")
    if claim_keyword_warnings:
        keywords = "、".join(item["keyword"] for item in claim_keyword_warnings[:3])
        risk_signals.append(f"偵測到可疑宣稱關鍵詞：{keywords}。")
    if interaction_warnings:
        risk_signals.append("知識庫找到可能的食藥／保健品交互作用警示。")
    elif knowledge_status == "not_found":
        risk_signals.append("目前知識庫未找到明確交互作用，但不代表一定安全。")
    elif knowledge_status in {"failed", "unavailable"}:
        risk_signals.append("知識檢索暫時無法使用，交互作用風險可能不完整。")

    risk_signals = _dedupe(risk_signals)
    if not risk_signals:
        risk_signals = ["目前未偵測到明顯高風險訊號，但不代表內容一定安全。"]

    main_claims = _dedupe(claim_texts)[:3]
    if not main_claims and _has_short_text_claim(original_text):
        main_claims = [original_text]
    if not main_claims:
        main_claims = ["未擷取到明確健康宣稱。"]

    return {
        "title": "保健食品風險分析",
        "input_type": _extract_input_type(pipeline_result),
        "risk_level": final_risk_level,
        "summary": _build_risk_summary(final_risk_level),
        "main_claims": main_claims[:3],
        "risk_signals": risk_signals[:6],
        "claim_keyword_warnings": claim_keyword_warnings,
        "interaction_warnings": interaction_warnings,
        "knowledge_status": knowledge_status,
        "knowledge_source": knowledge_source,
        "knowledge_disclaimer": knowledge_disclaimer,
        "evidence_sources": evidence_sources,
        "product_query_results": product_query_results,
        "product_query_disclaimer": "以下為目前資料中證況顯示為核可的產品紀錄，不代表購買推薦。",
        "source_disclaimer": "以下連結為本次分析實際引用的政府或醫院官方資料；來源仍可能更新，請以官方頁面最新內容為準。",
        "suggestion": "建議不要僅依此內容判斷；若涉及疾病、用藥或身體不適，請諮詢醫師或藥師。",
    }


def select_relevant_pipeline_results(pipeline_result: dict, intent_result: dict) -> dict:
    intent = intent_result.get("intent_type", "general_query")
    selected = {"intent_stage": pipeline_result.get("intent_stage", {})}
    if intent in {"product_query", "registration_query", "ingredient_effect_query"}:
        selected["product_query_stage"] = pipeline_result.get("product_query_stage", {})
    elif intent == "interaction_query":
        selected["knowledge_retrieval_stage"] = pipeline_result.get("knowledge_retrieval_stage", {})
    elif intent == "claim_analysis":
        selected["claim_detection_stage"] = pipeline_result.get("claim_detection_stage", {})
        selected["semantic_extraction_stage"] = pipeline_result.get("semantic_extraction_stage", {})
        selected["combined_semantic_result"] = pipeline_result.get("combined_semantic_result", {})
        selected["regulation_sources"] = resolve_sources("claim_regulation", "*")
    return selected


def _intent_sources(selected: dict, intent: str) -> list[dict]:
    allowed_supports = {
        "product_query": {"certificate_status", "approved_claim", "official_dataset_record", "ingredient_standard", "approved_effect", "dosage", "warning"},
        "registration_query": {"certificate_status", "official_dataset_record"},
        "ingredient_effect_query": {"ingredient_standard", "approved_effect", "approved_claim", "dosage", "warning", "labeling"},
        "interaction_query": {"medication_notice", "interaction", "warning"},
        "claim_analysis": {"labeling", "claim_regulation", "advertising_regulation"},
    }.get(intent, set())
    return [source for source in collect_used_sources(selected) if set(source.get("supports") or []) & allowed_supports]


def _common_report(intent: str, title: str, input_analysis: str, pipeline_result: dict, selected: dict) -> dict:
    return {
        "intent_type": intent,
        "title": title,
        "subtitle": "AI 輔助官方資料整理",
        "input_type": _extract_input_type(pipeline_result),
        "input_analysis": input_analysis,
        "summary": "",
        "warnings": [],
        "evidence_sources": _intent_sources(selected, intent),
        "source_disclaimer": "以下連結為本次分析實際引用的政府或醫院官方資料；來源仍可能更新，請以官方頁面最新內容為準。",
    }


def _product_result(selected: dict) -> dict:
    stage = selected.get("product_query_stage") or {}
    return stage.get("result") or {}


def _build_product_report(pipeline_result: dict, intent_result: dict, selected: dict) -> dict:
    result = _product_result(selected)
    products = result.get("products") or []
    valid = [item for item in products if item.get("certificate_validity") == "valid"]
    excluded = [item for item in products if item.get("certificate_validity") in {"expired", "revoked"}]
    subject = intent_result.get("query_subject") or "產品"
    report = _common_report("product_query", "保健食品產品查詢", f"使用者想查詢{subject}相關產品、品牌或申請商資訊。", pipeline_result, selected)
    report.update(
        query_subject=subject, products=valid, valid_product_count=len(valid),
        expired_product_count=sum(item.get("certificate_validity") == "expired" for item in products),
        excluded_records_summary={"total": len(excluded), "expired": sum(item.get("certificate_validity") == "expired" for item in excluded), "revoked": sum(item.get("certificate_validity") == "revoked" for item in excluded)},
        product_disclaimer="以下為目前官方資料中查到且證況顯示為核可的產品紀錄，不代表購買推薦。",
        summary=f"目前資料找到 {len(valid)} 筆證況顯示為核可的產品紀錄。",
    )
    return report


def _registration_status(products: list[dict]) -> str:
    states = [item.get("certificate_validity", "unknown") for item in products]
    if not states: return "not_found"
    if len(products) > 1: return "multiple_matches"
    return states[0] if states[0] in {"valid", "expired", "revoked"} else "unknown"


def _build_registration_report(pipeline_result: dict, intent_result: dict, selected: dict) -> dict:
    products = _product_result(selected).get("products") or []
    status = _registration_status(products)
    messages = {"valid": "目前資料顯示為核可。", "expired": "曾有核可紀錄，但目前證況顯示為失效。", "revoked": "曾有紀錄，但目前已註銷、撤銷或廢止。", "not_found": "目前資料未查到相符紀錄，不代表產品一定違法，可能是名稱不同或資料尚未更新。", "multiple_matches": "目前資料找到多筆相符紀錄，請以產品名稱或許可證字號進一步確認。", "unknown": "目前資料無法確認登記狀態。"}
    report = _common_report("registration_query", "保健食品登記查詢", "使用者想確認此產品的許可證、證況與登記資訊。", pipeline_result, selected)
    report.update(registration_status=status, products=products[:5], summary=messages[status])
    return report


def _build_ingredient_report(pipeline_result: dict, intent_result: dict, selected: dict) -> dict:
    products = (_product_result(selected).get("products") or [])[:5]
    unique = lambda key: list(dict.fromkeys(item.get(key) for item in products if item.get(key)))
    subject = intent_result.get("query_subject") or "產品"
    report = _common_report("ingredient_effect_query", "成分與功效查詢", f"使用者想查詢{subject}的成分、核准功效、宣稱或警語資訊。", pipeline_result, selected)
    report.update(products=products, ingredients=unique("functional_ingredients"), approved_effects=unique("health_effect"), approved_claims=unique("approved_claim"), notices=unique("notice"), warnings=unique("warning"), general_information=[])
    report["summary"] = f"整理目前資料中最多 {len(products)} 筆相符產品的成分與核准資訊。"
    return report


def _interaction_items(pipeline_result: dict, intent_result: dict) -> list[dict]:
    raw = ((pipeline_result.get("knowledge_retrieval_stage") or {}).get("result") or {}).get("interaction_results") or []
    objects = intent_result.get("query_objects") or []
    subject = intent_result.get("query_subject") or ""
    mode = intent_result.get("interaction_query_mode") or ("specific_pair" if subject and objects else "open_ended")
    selected = select_best_interaction_results(raw, [subject] if subject else [], objects, mode)
    output = []
    limit = 2 if mode == "specific_pair" else 3
    for item in selected[:limit]:
        output.append({"subject": item.get("subject", ""), "object": item.get("object", ""), "severity": item.get("severity", "unknown"), "reason": item.get("reason_mechanism") or item.get("description") or "", "recommendation": item.get("recommendation") or "建議使用前諮詢醫師或藥師", "evidence_sources": item.get("evidence_sources") or []})
    return output


def _build_interaction_report(pipeline_result: dict, intent_result: dict, selected: dict) -> dict:
    interactions = _interaction_items(pipeline_result, intent_result)
    mode = intent_result.get("interaction_query_mode") or "open_ended"
    levels = [item["severity"] for item in interactions]
    risk = max(levels or ["unknown"], key=_severity_rank)
    subject = intent_result.get("query_subject") or "相關保健品"
    objects = intent_result.get("query_objects") or []
    pair_label = f"{subject} × {objects[0]}" if objects else subject
    source_selection = {"intent_stage": selected.get("intent_stage", {}), "used_interactions": interactions}
    report = _common_report("interaction_query", "食藥／保健品交互作用分析", f"使用者想查詢{pair_label}的交互作用。" if mode == "specific_pair" else f"使用者想查詢{subject}可能涉及的食藥或保健品交互作用。", pipeline_result, source_selection)
    if mode == "specific_pair" and interactions:
        first = interactions[0]
        summary = f"目前知識資料顯示，{first['subject']}與{first['object']}可能有交互作用。{first['reason']} {first['recommendation']}".strip()
        suggestion = first["recommendation"]
    elif mode == "specific_pair":
        summary = f"目前知識庫未找到「{pair_label}」的明確配對資料，但不代表可以安全併用。"
        suggestion = "建議確認藥品正式名稱，並諮詢醫師或藥師。"
    else:
        summary = "找到可能的交互作用警示，請依實際用藥向醫師或藥師確認。" if interactions else "目前資料未找到明確交互作用，但不代表一定安全。"
        suggestion = "涉及用藥或身體不適時，請先諮詢醫師或藥師。"
    knowledge_result = ((pipeline_result.get("knowledge_retrieval_stage") or {}).get("result") or {})
    report.update(risk_level=risk, interaction_query_mode=mode, interaction_status="found" if interactions else "not_found", interaction_warnings=interactions, summary=summary, suggestion=suggestion, related_results_available=bool(knowledge_result.get("related_results_available")))
    return report


def _build_claim_report(pipeline_result: dict, intent_result: dict, selected: dict) -> dict:
    sanitized = dict(pipeline_result)
    sanitized.pop("knowledge_retrieval_stage", None)
    legacy = _generate_legacy_report(sanitized)
    report = _common_report("claim_analysis", "宣稱內容分析", "使用者想確認內容是否涉及誇大、疾病療效或違規宣稱。", pipeline_result, selected)
    report.update(risk_level=legacy["risk_level"], detected_claims=legacy["main_claims"], claim_keyword_warnings=legacy["claim_keyword_warnings"], risk_signals=legacy["risk_signals"], summary=legacy["summary"], suggestion=legacy["suggestion"])
    return report


def _build_general_report(pipeline_result: dict, selected: dict) -> dict:
    report = _common_report("general_query", "健康資訊查詢", "目前無法明確判斷查詢類型，以下提供簡要整理。", pipeline_result, selected)
    report["summary"] = "請補充產品名稱、許可證字號、成分、用藥或欲查核的宣稱，以取得更精確結果。"
    return report


def generate_demo_report(pipeline_result: dict) -> dict:
    intent_stage = pipeline_result.get("intent_stage") or {}
    intent_result = intent_stage.get("result") if intent_stage.get("status") == "success" else None
    if not intent_result:
        return _generate_legacy_report(pipeline_result)
    selected = select_relevant_pipeline_results(pipeline_result, intent_result)
    intent = intent_result.get("intent_type", "general_query")
    builders = {"product_query": _build_product_report, "registration_query": _build_registration_report, "ingredient_effect_query": _build_ingredient_report, "interaction_query": _build_interaction_report, "claim_analysis": _build_claim_report}
    if intent == "general_query": return _build_general_report(pipeline_result, selected)
    return builders[intent](pipeline_result, intent_result, selected)
