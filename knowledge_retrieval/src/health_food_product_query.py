from __future__ import annotations

try:
    from ..config.settings import NEO4J_DATABASE, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USERNAME
except ImportError:
    from config.settings import NEO4J_DATABASE, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USERNAME
from .health_food_product_loader import load_health_food_products
from .matching_utils import normalize_term
from .source_resolver import resolve_product_sources, resolve_sources

SOURCE_NAME = "health_food_produce_csv"
NOT_FOUND_WARNING = (
    "\u67e5\u7121\u8cc7\u6599\u4e0d\u4ee3\u8868\u7522\u54c1\u4e00\u5b9a\u4e0d\u5408\u6cd5"
    "\uff0c\u53ef\u80fd\u662f\u8cc7\u6599\u5c1a\u672a\u66f4\u65b0\u6216\u540d\u7a31\u4e0d\u4e00\u81f4\u3002"
)
PRODUCT_QUERY_WARNING = (
    "\u67e5\u5230\u8cc7\u6599\u4e0d\u4ee3\u8868\u7522\u54c1\u4e00\u5b9a\u9069\u5408\u4f7f\u7528"
    "\uff1b\u82e5\u8b49\u6cc1\u70ba\u5931\u6548\u3001\u8a3b\u92b7\u3001\u5ee2\u6b62\u6216\u64a4\u92b7"
    "\uff0c\u4e0d\u61c9\u8996\u70ba\u76ee\u524d\u6709\u6548\u6838\u53ef\u7522\u54c1\u3002"
)

VALID_WARNING = "\u76ee\u524d\u8cc7\u6599\u986f\u793a\u6b64\u7522\u54c1\u8b49\u6cc1\u70ba\u6838\u53ef\u3002"
EXPIRED_WARNING = (
    "\u6b64\u7522\u54c1\u66fe\u6709\u6838\u53ef\u8cc7\u6599\uff0c\u4f46\u76ee\u524d\u8b49\u6cc1\u986f\u793a"
    "\u70ba\u5931\u6548\uff0c\u4e0d\u61c9\u76f4\u63a5\u8996\u70ba\u76ee\u524d\u6709\u6548\u6838\u53ef\u7522\u54c1\u3002"
)
REVOKED_WARNING = (
    "\u6b64\u7522\u54c1\u66fe\u6709\u8cc7\u6599\u7d00\u9304\uff0c\u4f46\u76ee\u524d\u8b49\u6cc1\u986f\u793a"
    "\u70ba\u8a3b\u92b7\u3001\u5ee2\u6b62\u6216\u64a4\u92b7\uff0c\u4e0d\u61c9\u8996\u70ba\u6709\u6548\u6838\u53ef\u7522\u54c1\u3002"
)
UNKNOWN_WARNING = (
    "\u76ee\u524d\u7121\u6cd5\u78ba\u8a8d\u6b64\u7522\u54c1\u8b49\u6cc1\u662f\u5426\u4ecd\u6709\u6548"
    "\uff0c\u5efa\u8b70\u9032\u4e00\u6b65\u67e5\u8b49\u5b98\u65b9\u8cc7\u6599\u3002"
)

REVOKED_TERMS = ("\u8a3b\u92b7", "\u5ee2\u6b62", "\u64a4\u92b7")
EXPIRED_TERMS = ("\u672c\u8b49\u5931\u6548", "\u5931\u6548", "\u903e\u671f")
VALID_TERM = "\u6838\u53ef"

VALIDITY_RANK = {
    "valid": 0,
    "unknown": 1,
    "expired": 2,
    "revoked": 3,
}


def classify_certificate_status(status: str) -> dict:
    text = str(status or "").strip()
    if any(term in text for term in REVOKED_TERMS):
        return {
            "certificate_validity": "revoked",
            "certificate_status_warning": REVOKED_WARNING,
        }
    if any(term in text for term in EXPIRED_TERMS):
        return {
            "certificate_validity": "expired",
            "certificate_status_warning": EXPIRED_WARNING,
        }
    if VALID_TERM in text:
        return {
            "certificate_validity": "valid",
            "certificate_status_warning": VALID_WARNING,
        }
    return {
        "certificate_validity": "unknown",
        "certificate_status_warning": UNKNOWN_WARNING,
    }


def query_health_food_product(
    product_name: str | None = None,
    certificate_no: str | None = None,
    company_name: str | None = None,
    max_results: int = 10,
    adapter: str = "local_csv",
) -> dict:
    query = {
        "product_name": product_name or "",
        "certificate_no": certificate_no or "",
        "company_name": company_name or "",
        "adapter": adapter,
        "max_results": max_results,
    }

    if adapter == "neo4j":
        return _query_health_food_product_neo4j(query)
    if adapter != "local_csv":
        return _failed(query, f"Unsupported product query adapter: {adapter}")
    return _query_health_food_product_local_csv(query)


def _query_health_food_product_local_csv(query: dict) -> dict:
    rows = load_health_food_products()
    matches = []
    for row in rows:
        if _is_row_match(row, query):
            item = _with_certificate_validity(dict(row))
            item["source"] = SOURCE_NAME
            matches.append(item)

    sorted_matches = _sort_products(matches)
    limited = sorted_matches[: max(0, int(query.get("max_results") or 0))]
    return _success(query, limited)


def _query_health_food_product_neo4j(query: dict) -> dict:
    if not NEO4J_PASSWORD:
        return _failed(
            query,
            "NEO4J_PASSWORD is not set. Use adapter='local_csv' or set Neo4j credentials.",
        )

    try:
        from neo4j import GraphDatabase
    except ImportError:
        return _failed(query, "The neo4j package is not installed. Run: pip install neo4j")

    product_norm = normalize_term(query.get("product_name", ""))
    certificate_norm = normalize_term(query.get("certificate_no", ""))
    company_norm = normalize_term(query.get("company_name", ""))

    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))
        driver.verify_connectivity()
        try:
            with driver.session(database=NEO4J_DATABASE) as session:
                result = session.run(
                    """
                    MATCH (p:Product)
                    OPTIONAL MATCH (c:Company)-[:APPLIED_FOR]->(p)
                    WHERE
                      ($product_norm = "" OR p.normalized_name CONTAINS $product_norm)
                      AND ($certificate_norm = "" OR toLower(p.certificate_no) CONTAINS $certificate_norm)
                      AND ($company_norm = "" OR c.normalized_name CONTAINS $company_norm)
                    RETURN
                      p.certificate_no AS certificate_no,
                      p.category AS category,
                      p.name AS product_name,
                      p.approval_date AS approval_date,
                      c.name AS company_name,
                      p.certificate_status AS certificate_status
                    LIMIT $limit
                    """,
                    product_norm=product_norm,
                    certificate_norm=certificate_norm,
                    company_norm=company_norm,
                    limit=max(0, int(query.get("max_results") or 0)),
                )
                products = []
                for record in result:
                    products.append(
                        _with_certificate_validity(
                            {
                                "certificate_no": record.get("certificate_no") or "",
                                "category": record.get("category") or "",
                                "product_name": record.get("product_name") or "",
                                "approval_date": record.get("approval_date") or "",
                                "company_name": record.get("company_name") or "",
                                "certificate_status": record.get("certificate_status") or "",
                                "functional_ingredients": "",
                                "health_effect": "",
                                "approved_claim": "",
                                "warning": "",
                                "notice": "",
                                "source": "neo4j",
                            }
                        )
                    )
                return _success(query, _sort_products(products))
        finally:
            driver.close()
    except Exception as exc:
        return _failed(query, f"Neo4j product query failed: {exc}")


def _with_certificate_validity(product: dict) -> dict:
    product.update(classify_certificate_status(product.get("certificate_status", "")))
    product["evidence_sources"] = resolve_product_sources(product)
    if not product.get("product_source_url"):
        product["product_source_url"] = ""
        product["product_source_id"] = ""
        product["product_source_title"] = "官方資料集紀錄"
    return product


def _sort_products(products: list[dict]) -> list[dict]:
    return sorted(
        products,
        key=lambda item: VALIDITY_RANK.get(item.get("certificate_validity", "unknown"), 9),
    )


def _is_row_match(row: dict, query: dict) -> bool:
    product_query = normalize_term(query.get("product_name", ""))
    certificate_query = normalize_term(query.get("certificate_no", ""))
    company_query = normalize_term(query.get("company_name", ""))

    if product_query and not _contains(product_query, row.get("product_name", "")):
        return False
    if certificate_query and not _contains(certificate_query, row.get("certificate_no", "")):
        return False
    if company_query and not _contains(company_query, row.get("company_name", "")):
        return False
    return bool(product_query or certificate_query or company_query)


def _contains(normalized_query: str, candidate: str) -> bool:
    normalized_candidate = normalize_term(candidate)
    return (
        normalized_query == normalized_candidate
        or normalized_query in normalized_candidate
        or normalized_candidate in normalized_query
    )


def _build_summary(products: list[dict]) -> dict:
    return {
        "total_found": len(products),
        "valid_count": sum(1 for item in products if item.get("certificate_validity") == "valid"),
        "expired_count": sum(1 for item in products if item.get("certificate_validity") == "expired"),
        "revoked_count": sum(1 for item in products if item.get("certificate_validity") == "revoked"),
        "unknown_count": sum(1 for item in products if item.get("certificate_validity") == "unknown"),
    }


def _success(query: dict, products: list[dict]) -> dict:
    return {
        "status": "success",
        "product_query_status": "found" if products else "not_found",
        "query": query,
        "products": products,
        "purchasable_candidates": [item for item in products if item.get("certificate_validity") == "valid"],
        "purchase_disclaimer": "以下為目前資料中證況顯示為核可的產品紀錄，不代表購買推薦。",
        "general_sources": _general_sources_for_query(query.get("product_name", "")),
        "summary": _build_summary(products),
        "warnings": [NOT_FOUND_WARNING, PRODUCT_QUERY_WARNING],
    }


def _failed(query: dict, message: str) -> dict:
    return {
        "status": "failed",
        "product_query_status": "failed",
        "query": query,
        "products": [],
        "purchasable_candidates": [],
        "purchase_disclaimer": "以下為目前資料中證況顯示為核可的產品紀錄，不代表購買推薦。",
        "general_sources": [],
        "summary": _build_summary([]),
        "warnings": [NOT_FOUND_WARNING, PRODUCT_QUERY_WARNING],
        "errors": [message],
    }


def _general_sources_for_query(product_name: str) -> list[dict]:
    sources = [
        *resolve_sources("health_food_rule", product_name),
        *resolve_sources("health_food_warning", product_name),
    ]
    return list({source["source_id"]: source for source in sources}.values())
