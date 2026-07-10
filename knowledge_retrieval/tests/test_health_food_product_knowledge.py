from __future__ import annotations

from pathlib import Path
import sys

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
for module_name in list(sys.modules):
    if (
        module_name == "src"
        or module_name.startswith("src.")
        or module_name == "config"
        or module_name.startswith("config.")
    ):
        sys.modules.pop(module_name, None)

from src import health_food_product_importer
from src.claim_detector import detect_claim_keywords
from src.health_food_product_importer import import_health_food_products_to_neo4j
from src.health_food_product_loader import STANDARD_FIELDS, load_health_food_products
from src.health_food_product_query import (
    classify_certificate_status,
    query_health_food_product,
)
from src.knowledge_retrieval_service import retrieve_health_interactions

CERT_A00235 = "\u885b\u90e8\u5065\u98df\u5b57\u7b2cA00235\u865f"
FISH_OIL = "\u9b5a\u6cb9"
DAYAN = "\u5927\u7814\u751f\u91ab"
ROOT_CURE = "\u6839\u6cbb"
GUARANTEED = "\u4fdd\u8b49\u6709\u6548"


def test_health_food_products_csv_loads_expected_rows():
    rows = load_health_food_products()

    assert 550 <= len(rows) <= 570
    assert set(STANDARD_FIELDS).issubset(rows[0].keys())


def test_health_food_product_loader_standardizes_fields():
    first = load_health_food_products()[0]

    assert first["certificate_no"] == CERT_A00235
    assert first["product_name"]
    assert first["company_name"]
    assert first["health_effect"]


def test_classify_certificate_status_valid():
    result = classify_certificate_status("\u6838\u53ef")

    assert result["certificate_validity"] == "valid"
    assert "\u6838\u53ef" in result["certificate_status_warning"]


def test_classify_certificate_status_expired():
    result = classify_certificate_status("\u672c\u8b49\u5931\u6548")

    assert result["certificate_validity"] == "expired"
    assert "\u5931\u6548" in result["certificate_status_warning"]


def test_classify_certificate_status_revoked_cancelled():
    result = classify_certificate_status("\u8a3b\u92b7")

    assert result["certificate_validity"] == "revoked"
    assert "\u8a3b\u92b7" in result["certificate_status_warning"]


def test_classify_certificate_status_revoked_annulled():
    result = classify_certificate_status("\u5ee2\u6b62")

    assert result["certificate_validity"] == "revoked"


def test_classify_certificate_status_unknown():
    result = classify_certificate_status("")

    assert result["certificate_validity"] == "unknown"
    assert "\u7121\u6cd5\u78ba\u8a8d" in result["certificate_status_warning"]


def test_product_name_partial_query_finds_fish_oil_with_validity_summary():
    result = query_health_food_product(product_name=FISH_OIL, max_results=20)

    assert result["status"] == "success"
    assert result["product_query_status"] == "found"
    assert result["summary"]["total_found"] >= 1
    assert "valid_count" in result["summary"]
    assert "expired_count" in result["summary"]
    assert any(FISH_OIL in item["product_name"] for item in result["products"])
    assert all("certificate_validity" in item for item in result["products"])
    assert all("certificate_status_warning" in item for item in result["products"])


def test_expired_products_sort_after_valid_products():
    result = query_health_food_product(product_name=FISH_OIL, max_results=100)
    validities = [item["certificate_validity"] for item in result["products"]]

    assert "valid" in validities
    assert "expired" in validities
    assert validities.index("valid") < validities.index("expired")


def test_certificate_no_query_finds_single_product_with_validity():
    result = query_health_food_product(certificate_no=CERT_A00235)

    assert result["product_query_status"] == "found"
    assert result["products"][0]["certificate_no"] == CERT_A00235
    assert result["products"][0]["certificate_validity"] == "valid"


def test_company_name_query_finds_records():
    result = query_health_food_product(company_name=DAYAN, max_results=5)

    assert result["product_query_status"] == "found"
    assert any(DAYAN in item["company_name"] for item in result["products"])


def test_product_query_not_found_does_not_claim_illegal():
    result = query_health_food_product(product_name="missing-product-XYZ")

    assert result["status"] == "success"
    assert result["product_query_status"] == "not_found"
    assert result["products"] == []
    assert "\u4e0d\u4ee3\u8868\u7522\u54c1\u4e00\u5b9a\u4e0d\u5408\u6cd5" in result["warnings"][0]
    assert "\u9055\u6cd5" not in "".join(result["warnings"])


def test_neo4j_import_missing_password_returns_clear_error(monkeypatch):
    monkeypatch.setattr(
        health_food_product_importer,
        "NEO4J_PASSWORD",
        None,
    )

    result = import_health_food_products_to_neo4j()

    assert result["status"] == "failed"
    assert "NEO4J_PASSWORD is not set" in result["errors"][0]


def test_existing_interaction_query_still_works():
    result = retrieve_health_interactions(
        extracted_information={"entities": {}, "label_information": {}},
        save_outputs=False,
    )

    assert result["status"] in {"success", "failed"}
    assert "interaction_results" in result or result.get("knowledge_status") == "unavailable"


def test_claim_keyword_detection_still_works():
    text = f"\u9019\u6b3e\u7522\u54c1\u53ef\u4ee5{ROOT_CURE}\u7cd6\u5c3f\u75c5\uff0c{GUARANTEED}\u3002"
    result = detect_claim_keywords(text)

    assert result["claim_keyword_status"] == "found"
    assert result["matches"]
