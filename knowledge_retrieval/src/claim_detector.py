from __future__ import annotations

from .claim_keyword_loader import load_claim_keywords, normalize_risk_level

WARNINGS = [
    "\u672c\u7d50\u679c\u70ba\u95dc\u9375\u8a5e\u521d\u6b65\u5075\u6e2c\uff0c\u9700\u642d\u914d\u4e0a\u4e0b\u6587\u5224\u65b7\u3002",
    "\u672a\u547d\u4e2d\u95dc\u9375\u8a5e\u4e0d\u4ee3\u8868\u5167\u5bb9\u5b8c\u5168\u6c92\u6709\u98a8\u96aa\u3002",
]


def _build_summary(matches: list[dict]) -> dict:
    return {
        "total_found": len(matches),
        "high_count": sum(1 for item in matches if item.get("risk_level") == "high"),
        "medium_count": sum(1 for item in matches if item.get("risk_level") == "medium"),
        "low_count": sum(1 for item in matches if item.get("risk_level") == "low"),
        "max_risk_weight": max((item.get("risk_weight", 0) for item in matches), default=0),
    }


def detect_claim_keywords(text: str, max_results: int = 20) -> dict:
    source_text = str(text or "")
    matches_by_keyword: dict[str, dict] = {}

    if source_text:
        for item in load_claim_keywords():
            keyword = item["keyword"]
            if keyword in source_text and keyword not in matches_by_keyword:
                matches_by_keyword[keyword] = {
                    "keyword": keyword,
                    "risk_level": normalize_risk_level(item.get("risk_level", "")),
                    "category": item.get("category", ""),
                    "risk_weight": int(item.get("risk_weight") or 0),
                    "reason": item.get("reason", ""),
                    "match_type": "substring",
                    "rule_source": "project_rule_dataset",
                }

    all_matches = sorted(
        matches_by_keyword.values(),
        key=lambda item: (-item["risk_weight"], item["keyword"]),
    )
    limited_matches = all_matches[: max(0, int(max_results or 0))]

    return {
        "status": "success",
        "claim_keyword_status": "found" if limited_matches else "not_found",
        "input_text_length": len(source_text),
        "matches": limited_matches,
        "summary": _build_summary(limited_matches),
        "warnings": WARNINGS,
    }
