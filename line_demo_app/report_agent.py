from __future__ import annotations

from typing import Any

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


def generate_demo_report(pipeline_result: dict) -> dict:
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
        "suggestion": "建議不要僅依此內容判斷；若涉及疾病、用藥或身體不適，請諮詢醫師或藥師。",
    }
