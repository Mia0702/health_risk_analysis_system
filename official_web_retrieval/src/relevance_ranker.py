from __future__ import annotations

import re

STOP_TERMS = {"可以", "哪些", "什麼", "是否", "資料", "官方", "請問", "一起", "使用者"}


def _terms(value: str) -> list[str]:
    chunks = re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z][a-zA-Z0-9-]+", str(value or "").lower())
    terms = []
    for chunk in chunks:
        if chunk in STOP_TERMS:
            continue
        if re.fullmatch(r"[\u4e00-\u9fff]+", chunk) and len(chunk) > 2:
            terms.extend(chunk[index:index + 2] for index in range(len(chunk) - 1))
        else:
            terms.append(chunk)
    return terms


def rank_official_page_relevance(link_result: dict, query: str) -> dict:
    content = link_result.get("content") or {}
    haystack = f"{content.get('title', '')} {content.get('text', '')}".lower()
    query_terms = list(dict.fromkeys(_terms(query)))
    matched = [term for term in query_terms if term in haystack]
    score = len(matched) / len(query_terms) if query_terms else 0.0
    return {
        "is_relevant": bool(query_terms) and score >= 0.5,
        "score": round(score, 4),
        "query_terms": query_terms,
        "matched_terms": matched,
    }
