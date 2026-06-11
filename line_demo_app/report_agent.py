from __future__ import annotations

from typing import Any

HIGH_KEYWORDS = [
    "根治",
    "治療",
    "逆轉",
    "不用洗腎",
    "不洗腎",
    "不透析",
    "多活",
    "延壽",
    "活十年",
    "多活十年",
    "保證有效",
    "100%",
    "永久改善",
    "完全治癒",
]

MEDIUM_KEYWORDS = [
    "新研發",
    "突破",
    "奇蹟",
    "神奇",
    "獨門秘方",
    "權威推薦",
    "醫師推薦",
    "諾貝爾",
    "研究指出",
    "科學證實",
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
    "medical_treatment_claim": "疑似疾病治療或醫療效能宣稱",
    "absolute_effect_claim": "使用絕對化或保證效果語句",
    "vague_scientific_claim": "研究或科學證據描述不明確",
    "unsupported_certainty": "效果宣稱缺乏明確支持來源",
    "celebrity_or_expert_authority_claim": "使用專家或權威背書",
}

LIFESPAN_KEYWORDS = {"多活", "延壽", "活十年", "多活十年"}
TREATMENT_KEYWORDS = {"根治", "治療", "逆轉", "不用洗腎", "不洗腎", "不透析", "永久改善", "完全治癒"}
ABSOLUTE_KEYWORDS = {"保證有效", "100%"}
INNOVATION_KEYWORDS = {"新研發", "突破"}
MIRACLE_KEYWORDS = {"奇蹟", "神奇", "獨門秘方"}
AUTHORITY_KEYWORDS = {"權威推薦", "醫師推薦", "諾貝爾"}
SCIENCE_KEYWORDS = {"研究指出", "科學證實"}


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
                claim = item.get("claim")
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
    found = []
    for keyword in keywords:
        if keyword.lower() in text_lower and keyword not in found:
            found.append(keyword)
    return found


def _extract_original_text(pipeline_result: dict) -> str:
    original_input = pipeline_result.get("original_input", {})
    if isinstance(original_input, dict):
        for key in ("text", "url"):  # text first, then url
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
        return "系統偵測到可能涉及疾病治療、延壽或絕對化效果的宣稱，風險較高。"
    if risk_level == "medium":
        return "系統偵測到健康功效、研究背書或權威推薦相關宣稱，仍需要進一步查證。"
    if risk_level == "low":
        return "系統有偵測到宣稱，但目前未出現明顯高風險訊號。"
    return "目前輸入內容不足，無法判斷明確風險。"


def _build_keyword_signals(high_keywords: list[str], medium_keywords: list[str]) -> list[str]:
    keyword_set = set(high_keywords) | set(medium_keywords)
    signals = []

    if keyword_set & LIFESPAN_KEYWORDS:
        signals.append("出現延壽或壽命增加宣稱，可能屬於誇大效果")
    if keyword_set & TREATMENT_KEYWORDS:
        signals.append("疑似疾病治療或醫療效能宣稱")
    if keyword_set & ABSOLUTE_KEYWORDS:
        signals.append("使用絕對化或保證效果語句")
    if keyword_set & INNOVATION_KEYWORDS:
        signals.append("使用新研發或突破式語句，需確認是否有可靠證據")
    if keyword_set & MIRACLE_KEYWORDS:
        signals.append("使用奇蹟、神奇或獨門秘方語句，需確認是否有可靠證據")
    if keyword_set & AUTHORITY_KEYWORDS:
        signals.append("使用專家或權威背書")
    if keyword_set & SCIENCE_KEYWORDS:
        signals.append("研究或科學證據描述不明確")

    return signals


def _has_short_text_claim(text: str) -> bool:
    return bool(text and len(text.strip()) <= 120 and not text.lower().startswith(("http://", "https://")))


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
        kw for kw in _dedupe(matched_medium_keywords) if kw not in matched_high_keywords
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

    # risk signals from flags and keyword matches
    if "disease_treatment" in claim_categories:
        risk_signals.append("疑似疾病治療或醫療效能宣稱")
    if any(category in claim_categories for category in ["health_benefit", "disease_prevention"]):
        risk_signals.append("涉及健康功效或疾病預防宣稱，仍需要進一步查證")

    for flag in all_flags:
        description = RISK_FLAG_DESCRIPTIONS.get(flag)
        if description:
            risk_signals.append(description)

    risk_signals.extend(_build_keyword_signals(matched_high_keywords, matched_medium_keywords))

    if matched_high_keywords or matched_medium_keywords or claims:
        risk_signals.append("效果宣稱需進一步查證")

    risk_signals = _dedupe(risk_signals)

    if not risk_signals:
        if risk_level == "low":
            risk_signals = ["目前未偵測到明顯高風險宣稱"]
        else:
            risk_signals = ["未偵測到足夠可分析宣稱"]

    # preserve original input if claims are missing
    main_claims = _dedupe(claim_texts)[:3]
    if not main_claims and _has_short_text_claim(original_text):
        main_claims = [original_text]
    if not main_claims:
        main_claims = ["目前尚未偵測到可分析的主要宣稱。"]

    return {
        "title": "風險分析摘要",
        "input_type": _extract_input_type(pipeline_result),
        "risk_level": risk_level,
        "summary": _build_risk_summary(risk_level),
        "main_claims": main_claims,
        "risk_signals": risk_signals[:6],
        "suggestion": "建議不要僅依此內容判斷，若涉及疾病治療應諮詢專業醫師。",
    }
