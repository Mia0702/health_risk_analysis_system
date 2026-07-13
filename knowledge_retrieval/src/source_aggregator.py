from __future__ import annotations

from .source_validator import normalize_url, validate_source

SOURCE_PRIORITY = {"official_product_page": 0, "government_regulation": 1,
                   "government_announcement": 1, "government_education": 2,
                   "hospital_education": 3, "official_dataset": 4}


def _walk_used_sources(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"evidence_sources", "general_sources", "regulation_sources"} and isinstance(child, list):
                yield from (item for item in child if isinstance(item, dict))
            else:
                yield from _walk_used_sources(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_used_sources(child)


def collect_used_sources(pipeline_result: dict, max_sources: int = 5) -> list[dict]:
    unique = {}
    for source in _walk_used_sources(pipeline_result or {}):
        if not validate_source(source)["is_valid"]:
            continue
        key = normalize_url(source.get("url", ""))
        if key:
            unique.setdefault(key, dict(source))
    ordered = sorted(unique.values(), key=lambda item: (
        SOURCE_PRIORITY.get(item.get("source_type", ""), 99), item.get("title", "")))
    return ordered[:max(0, int(max_sources))]
