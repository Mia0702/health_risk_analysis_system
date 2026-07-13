from __future__ import annotations

import re

INTENT_KEYWORDS = {
    "product_query": ["品牌", "廠牌", "產品", "廠商", "申請商", "有哪些", "可以買", "哪些可以選", "推薦", "哪一款", "哪些魚油"],
    "registration_query": ["登記", "核可", "合法", "許可證", "許可證字號", "衛福部", "食藥署", "字號", "證況", "有沒有登記", "是否有效", "是否失效", "登記在案"],
    "ingredient_effect_query": ["成分", "成份", "功效", "作用", "含有什麼", "核准功效", "核准宣稱", "警語", "注意事項"],
    "interaction_query": ["一起吃", "能一起吃嗎", "可以一起吃嗎", "不能和什麼吃", "不能跟什麼一起吃", "交互作用", "衝突", "禁忌", "食藥衝突", "和藥物", "搭配", "服藥", "正在吃", "可以吃魚油嗎"],
    "claim_analysis": ["誇大", "宣稱", "廣告", "有效嗎", "真嗎", "真的假的", "能治療嗎", "可以治癒嗎", "可以根治嗎", "違規", "詐騙", "保證有效", "抗癌", "治療", "治癒", "根治"],
}

PRIORITY = ["interaction_query", "registration_query", "claim_analysis", "product_query", "ingredient_effect_query"]


def should_show_risk_level(intent_type: str) -> bool:
    return intent_type in {"interaction_query", "claim_analysis"}


def should_show_interactions(intent_type: str) -> bool:
    return intent_type == "interaction_query"


def _semantic_terms(semantic_result: dict | None) -> list[str]:
    if not isinstance(semantic_result, dict):
        return []
    terms = []
    for value in semantic_result.values():
        if isinstance(value, str):
            terms.append(value)
        elif isinstance(value, list):
            terms.extend(str(item) for item in value if isinstance(item, (str, int)))
        elif isinstance(value, dict):
            terms.extend(_semantic_terms(value))
    return terms


def _query_subject(text: str, semantic_result: dict | None) -> str:
    known = ["魚油", "紅麴", "銀杏", "葡萄柚", "抗凝血劑", "降血壓藥物", "糖尿病"]
    for term in known + _semantic_terms(semantic_result):
        term = str(term).strip()
        if term and term in text and term not in {"產品", "品牌"}:
            return term
    return ""


def classify_user_intent(text: str, semantic_result: dict | None = None) -> dict:
    text = str(text or "").strip()
    matches = {intent: [keyword for keyword in keywords if keyword in text]
               for intent, keywords in INTENT_KEYWORDS.items()}
    semantic_blob = " ".join(_semantic_terms(semantic_result)).lower()
    if any(signal in semantic_blob for signal in ["disease_treatment", "medical_treatment_claim", "absolute_effect_claim"]):
        matches["claim_analysis"].append("semantic_claim_signal")
    matched_intents = [intent for intent, keywords in matches.items() if keywords]

    has_product_word = bool(matches["product_query"])
    product_registration_special = has_product_word and bool(matches["registration_query"]) and any(
        word in text for word in ["有哪些", "品牌", "廠牌", "哪些可以選"])
    strong_product_request = any(word in text for word in ["品牌", "廠牌", "廠商", "申請商", "可以買", "哪些可以選", "推薦", "哪一款", "哪些魚油"])
    if product_registration_special:
        primary = "product_query"
    elif matches["ingredient_effect_query"] and not strong_product_request and not any(
        matches[intent] for intent in ["interaction_query", "registration_query", "claim_analysis"]
    ):
        primary = "ingredient_effect_query"
    else:
        primary = next((intent for intent in PRIORITY if intent in matched_intents), "general_query")

    secondary = [intent for intent in PRIORITY if intent in matched_intents and intent != primary]
    subject = _query_subject(text, semantic_result)
    object_terms = [term for term in [
        "抗凝血劑", "降血壓藥物", "降血壓藥", "高血壓藥", "抗高血壓藥",
        "antihypertensive drugs", "antihypertensive", "Statin", "紅麴", "銀杏", "葡萄柚",
    ] if term.lower() in text.lower() and term != subject]
    if primary == "interaction_query" and not object_terms:
        pair_match = re.search(r"(?:跟|和)\s*([^，。？！,?]+?)(?:一起吃|併用|有衝突|衝突|搭配|吃|嗎|\?|？)", text, re.IGNORECASE)
        if pair_match:
            candidate = pair_match.group(1).strip()
            if candidate and candidate not in {"什麼", "哪些", "甚麼"} and "什麼" not in candidate:
                object_terms.append(candidate)
    flags = {
        "show_risk_level": should_show_risk_level(primary),
        "show_product_list": primary in {"product_query", "registration_query"},
        "show_registration": primary in {"product_query", "registration_query"} or "registration_query" in secondary,
        "show_ingredients": primary in {"product_query", "ingredient_effect_query"} or bool(matches["ingredient_effect_query"]),
        "show_interactions": should_show_interactions(primary),
        "show_claim_analysis": primary == "claim_analysis",
        "show_sources": True,
    }
    return {
        "intent_type": primary,
        "secondary_intents": secondary,
        "confidence": 0.95 if matched_intents else 0.4,
        "query_subject": subject,
        "query_objects": object_terms,
        "matched_keywords": matches.get(primary, []),
        "registration_filter": "valid_only" if product_registration_special else None,
        "include_ingredients": flags["show_ingredients"],
        "include_registration": flags["show_registration"],
        "interaction_query_mode": "specific_pair" if primary == "interaction_query" and subject and object_terms else "open_ended",
        "display_flags": flags,
    }
