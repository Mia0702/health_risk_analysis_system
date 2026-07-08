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
    "medical_treatment_claim": "Claims to treat, cure, or prevent disease need medical evidence.",
    "absolute_effect_claim": "Uses absolute effect language that may overstate certainty.",
    "vague_scientific_claim": "Uses scientific-sounding wording without enough detail.",
    "unsupported_certainty": "States a conclusion with more certainty than the evidence supports.",
    "celebrity_or_expert_authority_claim": "Relies on authority or endorsement rather than evidence.",
}

DISCLAIMER = (
    "Knowledge Retrieval is based on a limited local CSV dataset. It is not medical "
    "advice and cannot prove that an input is safe."
)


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
        return "High risk signals were found. Review carefully before trusting or sharing this content."
    if risk_level == "medium":
        return "Some risk signals were found. Treat the content as unverified until checked."
    if risk_level == "low":
        return "Only limited claim risk signals were found, but this does not confirm safety."
    return "The input did not provide enough structured evidence for a confident risk level."


def _has_short_text_claim(text: str) -> bool:
    return bool(text and len(text.strip()) <= 120 and not text.lower().startswith(("http://", "https://")))


def _extract_knowledge_stage(pipeline_result: dict) -> dict:
    return pipeline_result.get("knowledge_retrieval_stage", {}) or {}


def _severity_rank(value: str) -> int:
    return {"high": 3, "medium": 2, "low": 1, "unknown": 0}.get(value, 0)


def _max_risk_level(base: str, knowledge: str) -> str:
    ranks = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
    return max((base, knowledge), key=lambda value: ranks.get(value, 0))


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
                "recommendation": item.get("recommendation") or "Consult a qualified clinician or pharmacist.",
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
        return "No matching interaction was found in the local dataset. This does not mean the input is safe."
    if knowledge_status in {"failed", "unavailable"}:
        return "Knowledge Retrieval could not complete. The report continues with semantic analysis only."
    if knowledge_status == "disabled":
        return "Knowledge Retrieval was disabled for this run."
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
    interaction_warnings = _build_interaction_warnings(knowledge_stage)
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

    if "disease_treatment" in claim_categories:
        risk_signals.append("Disease treatment or prevention claim detected.")
    if any(category in claim_categories for category in ["health_benefit", "disease_prevention"]):
        risk_signals.append("Health benefit claim should be checked against reliable evidence.")

    for flag in all_flags:
        description = RISK_FLAG_DESCRIPTIONS.get(flag)
        if description:
            risk_signals.append(description)

    if matched_high_keywords:
        risk_signals.append(f"High-risk wording detected: {', '.join(matched_high_keywords[:3])}.")
    if matched_medium_keywords:
        risk_signals.append(f"Medium-risk wording detected: {', '.join(matched_medium_keywords[:3])}.")
    if interaction_warnings:
        risk_signals.append("Knowledge Retrieval found possible interaction warnings.")
    elif knowledge_status == "not_found":
        risk_signals.append("No interaction match was found, which is not proof of safety.")
    elif knowledge_status in {"failed", "unavailable"}:
        risk_signals.append("Knowledge Retrieval was unavailable, so interaction risk may be incomplete.")

    risk_signals = _dedupe(risk_signals)
    if not risk_signals:
        risk_signals = ["No major claim risk signal was detected in the extracted content."]

    main_claims = _dedupe(claim_texts)[:3]
    if not main_claims and _has_short_text_claim(original_text):
        main_claims = [original_text]
    if not main_claims:
        main_claims = ["No explicit health claim was extracted."]

    return {
        "title": "Health Risk Analysis Report",
        "input_type": _extract_input_type(pipeline_result),
        "risk_level": final_risk_level,
        "summary": _build_risk_summary(final_risk_level),
        "main_claims": main_claims[:3],
        "risk_signals": risk_signals[:6],
        "interaction_warnings": interaction_warnings,
        "knowledge_status": knowledge_status,
        "knowledge_source": knowledge_source,
        "knowledge_disclaimer": knowledge_disclaimer,
        "suggestion": "Do not use this result as medical advice. Confirm important decisions with qualified professionals.",
    }
