"""迴歸測試：Neo4jAdapter 的品牌欄位查詢錯誤。

已確認的根本原因（透過 `MATCH (p:Product) RETURN keys(p)` 直接查詢真實 Neo4j
資料庫確認，不是用猜的）：真實 Product 節點的品牌／申請商欄位叫做 `applicant`，
但 find_product() 的 Cypher 用的是 `p.brand`。Neo4j 對不存在的屬性一律回傳 NULL，
WHERE 子句遇到 NULL 視為不成立，所以只要有指定品牌，查詢永遠回傳 0 筆
（不管品牌對不對），這跟「跨品牌誤配」是不同方向的錯誤——不是誤配到別的品牌，
而是完全查不到，連正確品牌都找不到。

這裡用假的 Neo4j driver/session 取代真正的網路連線，並刻意重現「存取不存在的
屬性一律回傳 NULL」這個真實行為：只要 Cypher 字串裡還在用 `p.brand` 過濾品牌，
假 session 就會讓品牌過濾直接全部落空，藉此讓測試能真正反映真實資料庫的錯誤，
而不是隨便回傳假資料就通過。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.neo4j_adapter import Neo4jAdapter


class _FakeNeo4jRecord:
    def __init__(self, node: dict):
        self._node = node

    def __getitem__(self, key):
        if key == "p":
            return self._node
        raise KeyError(key)


class _FakeNeo4jSession:
    """模擬真實 Neo4j 行為：存取節點上不存在的屬性一律視為 NULL，
    WHERE 子句用 NULL 判斷一律視為不成立（等同篩掉該筆資料）。
    """

    def __init__(self, nodes: list[dict]):
        self._nodes = nodes

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        product = params.get("product")
        brand = params.get("brand")
        limit = params.get("limit")

        rows = self._nodes
        if product:
            rows = [n for n in rows if product.lower() in str(n.get("name", "")).lower()]

        if brand:
            if "p.brand" in query:
                # 真實資料庫裡 Product 節點沒有 brand 屬性，只要 Cypher 還在用
                # p.brand 過濾，這裡就要重現「永遠查不到」的真實行為。
                rows = []
            elif "p.applicant" in query:
                rows = [n for n in rows if brand.lower() in str(n.get("applicant", "")).lower()]

        if limit is not None:
            rows = rows[:limit]
        return [_FakeNeo4jRecord(n) for n in rows]


class _FakeNeo4jDriver:
    def __init__(self, nodes: list[dict]):
        self._nodes = nodes

    def session(self):
        return _FakeNeo4jSession(self._nodes)


def _make_adapter(nodes: list[dict]) -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = True
    adapter.driver = _FakeNeo4jDriver(nodes)
    return adapter


# 節點欄位對應真實 Neo4j Product 節點 schema（已用
# `MATCH (p:Product) RETURN keys(p)` 對真實資料庫確認過）：
# license_no, name, category, approval_date, applicant, status, url
DAYAN_NODE = {
    "license_no": "衛部健食字第A00458號",
    "name": "大研德國極品魚油軟膠囊",
    "applicant": "大研生醫國際股份有限公司",
    "category": "調節血脂",
    "status": "核可",
    "approval_date": "2014/04/14",
    "url": "https://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?nodeID=162&id=458",
}

OTHER_COMPANY_NODE = {
    "license_no": "衛部健食字第A00999號",
    "name": "德國機能魚油軟膠囊",
    "applicant": "德益網股份有限公司",
    "category": "調節血脂",
    "status": "核可",
    "approval_date": "2020/01/01",
    "url": "",
}


def test_specifying_brand_no_longer_always_returns_zero_results():
    """驗收：指定品牌時不再全部回傳 0 筆（重現並驗證修正前的失敗案例）。"""
    adapter = _make_adapter([DAYAN_NODE, OTHER_COMPANY_NODE])

    matches = adapter.find_product(
        brand_name="大研生醫國際股份有限公司", product_name="魚油", max_results=10, debug=False
    )

    assert len(matches) >= 1


def test_correct_applicant_hits():
    """驗收：正確 applicant 可命中。"""
    adapter = _make_adapter([DAYAN_NODE, OTHER_COMPANY_NODE])

    matches = adapter.find_product(
        brand_name="大研生醫國際股份有限公司", product_name="魚油", max_results=10, debug=False
    )

    assert len(matches) == 1
    assert matches[0]["applicant"] == "大研生醫國際股份有限公司"


def test_wrong_applicant_does_not_hit():
    """驗收：錯誤 applicant 不可命中（品牌比對仍須拒絕其他公司）。"""
    adapter = _make_adapter([DAYAN_NODE, OTHER_COMPANY_NODE])

    matches = adapter.find_product(
        brand_name="德益網股份有限公司", product_name="大研德國極品魚油軟膠囊", max_results=10, debug=False
    )

    assert matches == []


def test_cross_company_product_name_overlap_is_rejected():
    """規則 4：兩家公司都有「魚油」相關產品時，指定品牌仍必須拒絕另一家公司的產品。"""
    adapter = _make_adapter([DAYAN_NODE, OTHER_COMPANY_NODE])

    matches = adapter.find_product(brand_name="大研生醫國際股份有限公司", product_name="魚油", max_results=10, debug=False)

    assert len(matches) == 1
    assert all(m["applicant"] != "德益網股份有限公司" for m in matches)


def test_known_alias_colloquial_brand_matches_via_alias_table():
    """「大研生醫」已於 KNOWN_BRAND_ALIASES 明確對應到「大研生醫國際股份有限公司」
    （同品牌近似產品候選流程新增的別名），因此透過既有別名表應該要能正常命中，
    不是模糊比對，而是查表命中。
    """
    adapter = _make_adapter([DAYAN_NODE])

    matches = adapter.find_product(brand_name="大研生醫", product_name="魚油", max_results=10, debug=False)

    assert len(matches) == 1
    assert matches[0]["applicant"] == "大研生醫國際股份有限公司"


def test_colloquial_brand_without_alias_is_not_fuzzily_matched():
    """規則 5：口語品牌與公司全銜沒有明確 alias 對應時，不可以模糊比對成功。"""
    adapter = _make_adapter([DAYAN_NODE])

    matches = adapter.find_product(brand_name="大研", product_name="魚油", max_results=10, debug=False)

    assert matches == []


def test_no_brand_given_keeps_product_name_only_behavior():
    """未指定品牌時，維持原本只依產品名稱搜尋的行為。"""
    adapter = _make_adapter([DAYAN_NODE, OTHER_COMPANY_NODE])

    matches = adapter.find_product(brand_name=None, product_name="魚油", max_results=10, debug=False)

    assert len(matches) == 2
