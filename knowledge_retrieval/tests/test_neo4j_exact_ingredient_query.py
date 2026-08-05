"""迴歸測試：Neo4jAdapter.get_exact_product_with_ingredients()——精確產品成分
補查專用，讀取 (Product)-[:CONTAINS]->(Ingredient) 關係。

不得影響 find_product()／find_similar_by_brand()／_build_product_dict()：
那些是給一般搜尋用的，身分不夠確定，固定回傳 ingredients=[]，只有這個精確
查詢方法才會真的讀取 CONTAINS 關係。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.neo4j_adapter import Neo4jAdapter

A00458_PERMIT = "衛部健食字第A00458號"
A00458_NAME = "大研德國極品魚油軟膠囊"
A00458_APPLICANT = "大研生醫國際股份有限公司"


class _FakeRecord:
    def __init__(self, product: dict, ingredient_names: list[str]):
        self._data = {"product": product, "ingredient_names": ingredient_names}

    def __getitem__(self, key):
        return self._data[key]


class _FakeSession:
    """模擬一個小型圖：一筆 Product 節點，透過 CONTAINS 連到兩個 Ingredient
    節點（DHA、魚油(EPA/DHA)），另一筆完全無關的 Product 節點沒有任何
    CONTAINS 關係（驗證 OPTIONAL MATCH 不會因為沒有關係就整筆漏掉)。
    """

    _GRAPH = {
        A00458_PERMIT: {
            "product": {"name": A00458_NAME, "applicant": A00458_APPLICANT, "license_no": A00458_PERMIT, "url": "http://example.com/a00458"},
            "ingredients": ["DHA", "魚油(EPA/DHA)"],
        },
        "衛部健食字第X99999號": {
            "product": {"name": "無成分關聯的測試產品", "applicant": "測試公司", "license_no": "衛部健食字第X99999號", "url": None},
            "ingredients": [],
        },
    }

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        if "license_no" in params:
            entry = self._GRAPH.get(params["license_no"])
        else:
            entry = None
            for candidate in self._GRAPH.values():
                if (
                    candidate["product"]["name"] == params.get("product_name")
                    and candidate["product"]["applicant"] == params.get("applicant")
                ):
                    entry = candidate
                    break
        if not entry:
            return []
        return [_FakeRecord(dict(entry["product"]), list(entry["ingredients"]))]


class _FakeDriver:
    def session(self):
        return _FakeSession()


def _make_adapter() -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = True
    adapter.driver = _FakeDriver()
    return adapter


def test_exact_query_by_permit_number_reads_contains_ingredients():
    adapter = _make_adapter()
    result = adapter.get_exact_product_with_ingredients(license_no=A00458_PERMIT)

    assert result is not None
    assert result["matched_product_name"] == A00458_NAME
    assert result["matched_applicant"] == A00458_APPLICANT
    assert result["health_food_permit_number"] == A00458_PERMIT
    assert result["ingredients"] == ["DHA", "魚油(EPA/DHA)"]
    assert result["ingredient_data_scope"] == "knowledge_graph_related_ingredients"
    assert result["source_url"] == "http://example.com/a00458"


def test_exact_query_by_name_and_applicant_when_no_permit():
    adapter = _make_adapter()
    result = adapter.get_exact_product_with_ingredients(product_name=A00458_NAME, applicant=A00458_APPLICANT)

    assert result is not None
    assert result["ingredients"] == ["DHA", "魚油(EPA/DHA)"]


def test_product_without_any_contains_relationship_returns_empty_ingredients():
    """OPTIONAL MATCH 確保沒有 CONTAINS 關係的產品仍然找得到節點本身，
    只是 ingredients 為空清單，不是整筆查詢失敗。
    """
    adapter = _make_adapter()
    result = adapter.get_exact_product_with_ingredients(license_no="衛部健食字第X99999號")

    assert result is not None
    assert result["ingredients"] == []


def test_no_match_returns_none():
    adapter = _make_adapter()
    result = adapter.get_exact_product_with_ingredients(license_no="衛部健食字第不存在號")
    assert result is None


def test_general_find_product_is_not_affected_and_still_returns_empty_ingredients():
    """一般搜尋（find_product／_build_product_dict）完全不受影響，仍固定
    回傳 ingredients=[]，不會因為新增精確查詢方法就意外一起改變行為。
    """
    node = {"name": A00458_NAME, "applicant": A00458_APPLICANT, "license_no": A00458_PERMIT, "category": "衛署健食字"}
    built = Neo4jAdapter._build_product_dict(node)
    assert built["ingredients"] == []
