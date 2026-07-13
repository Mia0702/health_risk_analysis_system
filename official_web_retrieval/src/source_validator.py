from __future__ import annotations

from urllib.parse import urlsplit

from knowledge_retrieval.src.source_validator import hostname_is_allowed, is_homepage_url

SEARCH_PATH_MARKERS = ("/search", "/sitesearch", "/query")
SEARCH_QUERY_KEYS = {"q", "query", "keyword", "search", "searchword"}


def validate_official_candidate_url(url: str) -> dict:
    parsed = urlsplit(str(url or "").strip())
    errors = []
    if parsed.scheme.lower() != "https":
        errors.append("URL scheme must be https")
    if not hostname_is_allowed(parsed.hostname or ""):
        errors.append("hostname is not in the government/hospital allowlist")
    if is_homepage_url(url):
        errors.append("homepage is not a specific evidence page")
    query_keys = {part.split("=", 1)[0].lower() for part in parsed.query.split("&") if part}
    if any(marker in parsed.path.lower() for marker in SEARCH_PATH_MARKERS) or query_keys & SEARCH_QUERY_KEYS:
        errors.append("search result pages cannot be used as evidence")
    return {
        "is_valid": not errors,
        "url": str(url or "").strip(),
        "hostname": (parsed.hostname or "").lower(),
        "errors": errors,
    }


def validate_extracted_official_page(link_result: dict) -> dict:
    errors = []
    if not isinstance(link_result, dict) or link_result.get("status") != "success":
        errors.append("link_tool extraction did not succeed")
        return {"is_valid": False, "errors": errors}
    final_url = ((link_result.get("content") or {}).get("final_url")
                 or (link_result.get("url") or {}).get("final_url")
                 or link_result.get("final_url")
                 or ((link_result.get("input") or {}).get("url"))
                 or ((link_result.get("input") or {}).get("normalized_url")))
    url_check = validate_official_candidate_url(final_url)
    errors.extend(url_check["errors"])
    content = link_result.get("content") or {}
    if not str(content.get("title") or "").strip():
        errors.append("extracted page title is empty")
    if not str(content.get("text") or "").strip():
        errors.append("extracted page content is empty")
    return {"is_valid": not errors, "errors": errors, "final_url": final_url, "hostname": url_check.get("hostname", "")}
