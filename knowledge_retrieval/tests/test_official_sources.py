from __future__ import annotations

from knowledge_retrieval.src.health_food_product_query import query_health_food_product
from knowledge_retrieval.src.source_aggregator import collect_used_sources
from knowledge_retrieval.src.source_registry import SourceRegistry
from knowledge_retrieval.src.source_validator import validate_source


def source(**overrides):
    value = {
        "source_id": "test", "title": "具體衛教頁", "url": "https://www.fda.gov.tw/tc/page.aspx?id=1",
        "domain": "fda.gov.tw", "organization": "衛生福利部食品藥物管理署",
        "source_type": "government_education", "official_level": "official",
        "supports": ["warning"], "verification_status": "verified",
    }
    value.update(overrides)
    return value


def test_non_allowlisted_domain_is_rejected():
    assert validate_source(source(url="https://shop.example.com/article"))["verification_status"] == "rejected"


def test_http_is_rejected():
    assert not validate_source(source(url="http://www.fda.gov.tw/tc/page.aspx?id=1"))["is_valid"]


def test_specific_government_page_passes():
    assert validate_source(source())["is_valid"]
    assert validate_source(source(url="https://sp1.hso.mohw.gov.tw/page/1"))["is_valid"]


def test_allowlisted_hospital_page_passes():
    assert validate_source(source(url="https://www.ntuh.gov.tw/health/page/1", organization="國立臺灣大學醫學院附設醫院"))["is_valid"]


def test_homepage_is_not_specific_evidence():
    assert not validate_source(source(url="https://www.fda.gov.tw/"))["is_valid"]


def test_unverified_is_not_external_output():
    assert not validate_source(source(verification_status="unverified"))["is_valid"]


def test_duplicate_normalized_url_is_kept_once():
    one = source(url="https://www.fda.gov.tw/tc/page.aspx?b=2&a=1")
    two = source(source_id="two", url="https://www.fda.gov.tw/tc/page.aspx?a=1&b=2")
    assert len(collect_used_sources({"evidence_sources": [one, two]})) == 1


def test_source_output_is_limited_to_five():
    sources = [source(source_id=str(i), title=str(i), url=f"https://www.fda.gov.tw/tc/page.aspx?id={i}") for i in range(7)]
    assert len(collect_used_sources({"evidence_sources": sources})) == 5


def test_registry_loads_only_verified_sources():
    sources = SourceRegistry().all()
    assert len(sources) == 3
    assert all(item["verification_status"] == "verified" for item in sources)


def test_product_query_carries_verified_evidence_sources():
    result = query_health_food_product(product_name="魚油", max_results=5)
    assert result["products"]
    assert result["general_sources"]
    assert any(item["evidence_sources"] for item in result["products"])
    assert all(item["certificate_validity"] == "valid" for item in result["purchasable_candidates"])
    assert "不代表購買推薦" in result["purchase_disclaimer"]
