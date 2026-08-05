"""迴歸測試：ingredient_query 確認產品後的「同一產品身分」精確成分補查
（retrieve_exact_product_ingredient_enrichment()）。

背景（唯讀根因稽核已確認）：Supabase info_health_food 表結構上沒有
ingredients 欄位；舊版補查沿用 retrieve_product_info()／run_product_retrieval()
的 Supabase→Neo4j→TFDA「第一個找到就停止」鏈路，Supabase 對同一品名重新
查詢時還是會「找到」同一筆沒有成分的紀錄，導致 TFDA／Neo4j 永遠沒有機會被
查詢，即使兩者確實握有這項產品的成分關聯資料（TFDA「保健功效相關成分」、
Neo4j CONTAINS Ingredient 關係）。新函式改成分別、獨立查詢兩者。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import src.knowledge_retrieval_service as service


def _make_fake_tfda_adapter_cls(available=True, by_permit=None, by_search=None, raise_on_init=False):
    by_permit = by_permit or {}
    by_search = by_search or []

    class _FakeTfdaAdapter:
        def __init__(self):
            if raise_on_init:
                raise ConnectionError("TFDA 模擬連線失敗")
            self.available = available

        def get_by_stable_id(self, opaque_id):
            return by_permit.get(opaque_id)

        def find_product(self, brand_name, product_name, max_results=10, debug=False):
            return by_search

    return _FakeTfdaAdapter


def _make_fake_neo4j_adapter_cls(available=True, product=None, raise_on_init=False):
    class _FakeNeo4jAdapter:
        def __init__(self):
            if raise_on_init:
                raise ConnectionError("Neo4j 模擬連線失敗")
            self.available = available

        def get_exact_product_with_ingredients(self, license_no=None, product_name=None, applicant=None):
            return product

    return _FakeNeo4jAdapter


A00458_PERMIT = "衛部健食字第A00458號"
A00458_NAME = "大研德國極品魚油軟膠囊"
A00458_APPLICANT = "大研生醫國際股份有限公司"


def _tfda_product(ingredients):
    return {
        "product_name": A00458_NAME,
        "matched_product_name": A00458_NAME,
        "matched_applicant": A00458_APPLICANT,
        "health_food_permit_number": A00458_PERMIT,
        "ingredients": ingredients,
        "record_source": "tfda",
        "source_url": "http://consumer.fda.gov.tw/example",
        "cache_updated_at": "2026-07-31",
    }


def _neo4j_product(ingredients):
    return {
        "product_name": A00458_NAME,
        "matched_product_name": A00458_NAME,
        "matched_applicant": A00458_APPLICANT,
        "health_food_permit_number": A00458_PERMIT,
        "ingredients": ingredients,
        "record_source": "neo4j",
        "source_url": "http://consumer.fda.gov.tw/example",
        "ingredient_data_scope": "knowledge_graph_related_ingredients",
    }


# ---------------------------------------------------------------------------
# 測試 1／2：Supabase 找到但沒有 ingredients 時，仍會查詢 TFDA 與 Neo4j，
# 不得再次被 Supabase first-found 中止（這裡直接測 retrieve_exact_product_
# ingredient_enrichment() 本身不呼叫 retrieve_product_info()／
# run_product_retrieval()，兩者都會被獨立嘗試）。
# ---------------------------------------------------------------------------


def test_both_tfda_and_neo4j_are_always_attempted(monkeypatch):
    monkeypatch.setattr(
        service,
        "TfdaAdapter",
        _make_fake_tfda_adapter_cls(by_permit={A00458_PERMIT: _tfda_product(["EPA 391 ~ 529 mg/g"])}),
    )
    monkeypatch.setattr(
        service,
        "Neo4jAdapter",
        _make_fake_neo4j_adapter_cls(product=_neo4j_product(["DHA"])),
    )

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert result["sources_attempted"] == ["tfda", "neo4j"]
    assert result["source_results"]["tfda"]["status"] == "found"
    assert result["source_results"]["neo4j"]["status"] == "found"


def test_supabase_finding_nothing_useful_does_not_block_tfda_or_neo4j(monkeypatch):
    """測試 2：函式本身完全不觸碰 Supabase，因此「Supabase 先找到但沒有
    成分」這種舊版根因不可能再發生；TFDA／Neo4j 各自的查詢結果互不影響。
    """
    monkeypatch.setattr(
        service,
        "TfdaAdapter",
        _make_fake_tfda_adapter_cls(by_permit={A00458_PERMIT: _tfda_product(["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"])}),
    )
    monkeypatch.setattr(service, "Neo4jAdapter", _make_fake_neo4j_adapter_cls(product=None))

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert result["status"] == "found"
    assert result["selected_source"] == "tfda"
    assert result["product"]["ingredients"] == ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"]


# ---------------------------------------------------------------------------
# 測試 3：TFDA 必須以許可證字號精確命中。
# ---------------------------------------------------------------------------


def test_tfda_matches_exactly_by_permit_number(monkeypatch):
    captured = {}

    class _FakeTfdaAdapter:
        def __init__(self):
            self.available = True

        def get_by_stable_id(self, opaque_id):
            captured["opaque_id"] = opaque_id
            return _tfda_product(["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"]) if opaque_id == A00458_PERMIT else None

        def find_product(self, brand_name, product_name, max_results=10, debug=False):
            return []

    monkeypatch.setattr(service, "TfdaAdapter", _FakeTfdaAdapter)
    monkeypatch.setattr(service, "Neo4jAdapter", _make_fake_neo4j_adapter_cls(product=None))

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert captured["opaque_id"] == A00458_PERMIT
    assert result["source_results"]["tfda"]["match_basis"] == "permit_number"
    assert result["source_results"]["tfda"]["status"] == "found"


# ---------------------------------------------------------------------------
# 測試 4：Neo4j 精確查詢可讀取 CONTAINS Ingredient。
# ---------------------------------------------------------------------------


def test_neo4j_exact_query_reads_contains_ingredients(monkeypatch):
    captured = {}

    class _FakeNeo4jAdapter:
        def __init__(self):
            self.available = True

        def get_exact_product_with_ingredients(self, license_no=None, product_name=None, applicant=None):
            captured["license_no"] = license_no
            if license_no == A00458_PERMIT:
                return _neo4j_product(["DHA", "魚油(EPA/DHA)"])
            return None

    monkeypatch.setattr(service, "TfdaAdapter", _make_fake_tfda_adapter_cls(by_permit={}))
    monkeypatch.setattr(service, "Neo4jAdapter", _FakeNeo4jAdapter)

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert captured["license_no"] == A00458_PERMIT
    assert result["source_results"]["neo4j"]["status"] == "found"
    assert result["source_results"]["neo4j"]["product"]["ingredients"] == ["DHA", "魚油(EPA/DHA)"]
    assert result["source_results"]["neo4j"]["product"]["ingredient_data_scope"] == "knowledge_graph_related_ingredients"


# ---------------------------------------------------------------------------
# 測試 5：不得使用同品牌不同產品的成分。
# ---------------------------------------------------------------------------


def test_does_not_use_same_applicant_different_product_ingredients(monkeypatch):
    """「日本大研頂級魚油軟膠囊」與「大研德國極品魚油軟膠囊」申請商相同、
    品名不同、許可證也不同，不得被當成同一產品。
    """
    monkeypatch.setattr(
        service,
        "TfdaAdapter",
        _make_fake_tfda_adapter_cls(
            by_permit={},
            by_search=[
                {
                    "product_name": "日本大研頂級魚油軟膠囊",
                    "matched_product_name": "日本大研頂級魚油軟膠囊",
                    "matched_applicant": A00458_APPLICANT,
                    "health_food_permit_number": None,
                    "ingredients": ["FISH OIL"],
                }
            ],
        ),
    )
    monkeypatch.setattr(service, "Neo4jAdapter", _make_fake_neo4j_adapter_cls(product=None))

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    # 有許可證字號時只信任許可證字號比對，TFDA 的 get_by_stable_id 查無
    # 該許可證，不得再退回用「同申請商」的搜尋結果頂替。
    assert result["status"] == "not_found"
    assert result["product"] is None


# ---------------------------------------------------------------------------
# 測試 6／7：TFDA 與 Neo4j 都命中時，主要顯示 TFDA；Neo4j 不得疊加重複顯示。
# ---------------------------------------------------------------------------


def test_tfda_is_selected_as_primary_when_both_found(monkeypatch):
    monkeypatch.setattr(
        service,
        "TfdaAdapter",
        _make_fake_tfda_adapter_cls(by_permit={A00458_PERMIT: _tfda_product(["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"])}),
    )
    monkeypatch.setattr(service, "Neo4jAdapter", _make_fake_neo4j_adapter_cls(product=_neo4j_product(["DHA", "魚油(EPA/DHA)"])))

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert result["status"] == "found"
    assert result["selected_source"] == "tfda"
    # Neo4j 結果仍保留在 source_results 供除錯／佐證使用，但不是被選中顯示的來源。
    assert result["source_results"]["neo4j"]["status"] == "found"
    assert result["product"]["ingredients"] == ["EPA 391 ~ 529 mg/g", "DHA 259 ~ 351 mg/g"]


def test_neo4j_used_as_fallback_when_tfda_not_found(monkeypatch):
    monkeypatch.setattr(service, "TfdaAdapter", _make_fake_tfda_adapter_cls(by_permit={}))
    monkeypatch.setattr(service, "Neo4jAdapter", _make_fake_neo4j_adapter_cls(product=_neo4j_product(["DHA"])))

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert result["status"] == "found"
    assert result["selected_source"] == "neo4j"


def test_failed_source_is_not_reported_as_not_found(monkeypatch):
    """核對失敗（連線／執行錯誤）跟查無資料是兩種不同狀態，不得混為一談。"""
    monkeypatch.setattr(service, "TfdaAdapter", _make_fake_tfda_adapter_cls(raise_on_init=True))
    monkeypatch.setattr(service, "Neo4jAdapter", _make_fake_neo4j_adapter_cls(product=None))

    result = service.retrieve_exact_product_ingredient_enrichment(
        permit_number=A00458_PERMIT, product_name=A00458_NAME, applicant=A00458_APPLICANT
    )

    assert result["status"] == "failed"
    assert result["source_results"]["tfda"]["status"] == "failed"
