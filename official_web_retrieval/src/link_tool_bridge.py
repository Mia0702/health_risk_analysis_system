from __future__ import annotations

from research_pipeline.src.tool_importer import load_tool_function

from .relevance_ranker import rank_official_page_relevance
from .source_validator import validate_extracted_official_page, validate_official_candidate_url


def extract_official_candidate_page(url: str, query: str = "") -> dict:
    """Validate, extract through Link Tool, then assess relevance.

    Successful Link Tool extraction alone never produces verified evidence.
    """
    precheck = validate_official_candidate_url(url)
    if not precheck["is_valid"]:
        return {
            "status": "rejected",
            "verification_status": "rejected",
            "url_validation": precheck,
            "link_tool_result": None,
            "relevance": None,
            "verified_evidence": None,
        }

    analyze_link = load_tool_function("link_tool")
    link_result = analyze_link(url=url, save_outputs=False)
    page_validation = validate_extracted_official_page(link_result)
    if not page_validation["is_valid"]:
        return {
            "status": "rejected",
            "verification_status": "rejected",
            "url_validation": precheck,
            "page_validation": page_validation,
            "link_tool_result": link_result,
            "relevance": None,
            "verified_evidence": None,
        }

    relevance = rank_official_page_relevance(link_result, query)
    if not relevance["is_relevant"]:
        return {
            "status": "not_relevant",
            "verification_status": "unverified",
            "url_validation": precheck,
            "page_validation": page_validation,
            "link_tool_result": link_result,
            "relevance": relevance,
            "verified_evidence": None,
        }

    content = link_result.get("content") or {}
    evidence = {
        "title": content.get("title", ""),
        "url": page_validation["final_url"],
        "domain": page_validation["hostname"],
        "content_summary": str(content.get("text", ""))[:500],
        "verification_status": "verified",
        "relevance_score": relevance["score"],
        "extracted_by": "link_tool_bridge",
    }
    return {
        "status": "success",
        "verification_status": "verified",
        "url_validation": precheck,
        "page_validation": page_validation,
        "link_tool_result": link_result,
        "relevance": relevance,
        "verified_evidence": evidence,
    }
