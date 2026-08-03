"""迴歸測試：ingredient_query 同品牌近似產品候選流程。

案例：使用者問「大研生醫德國頂級魚油有哪些成分」，資料庫裡實際存在的是
name=大研德國極品魚油軟膠囊、applicant=大研生醫國際股份有限公司——品牌是同一家
（透過別名表：大研生醫 <-> 大研生醫國際股份有限公司），但品名用字不完全相同
（頂級 vs 極品），既有嚴格查詢（find_product，要求品名子字串完全相符）查無資料。

這裡測試的是「嚴格查無後才啟動」的同品牌近似品名搜尋（find_similar_by_brand／
get_by_stable_id／服務層 find_similar_brand_candidates／find_product_by_stable_id），
不改動既有的 find_product() 嚴格查詢行為。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.supabase_adapter import SupabaseAdapter
from src.adapters.neo4j_adapter import Neo4jAdapter
from src.adapters.tfda_adapter import TfdaAdapter
from src.knowledge_retrieval_service import (
    find_similar_brand_candidates,
    find_product_by_stable_id,
)


# ---------------------------------------------------------------------------
# 共用假資料：大研生醫（正確品牌）vs 金禾康（必須被排除的其他品牌）
# ---------------------------------------------------------------------------

DAYAN_INFO_HEALTH_FOOD_ROW = {
    "license_no": "衛部健食字第A00458號",
    "product_name": "大研德國極品魚油軟膠囊",
    "brand": "大研生醫國際股份有限公司",
    "company": "王子製藥股份有限公司新埔廠",
    "category": "調節血脂",
}

JINHEKANG_INFO_HEALTH_FOOD_ROW = {
    "license_no": "衛部健食字第B00999號",
    "product_name": "金禾康德國頂級魚油軟膠囊",
    "brand": "金禾康生技股份有限公司",
    "company": "金禾康生技股份有限公司",
    "category": "調節血脂",
}


# --- Supabase --------------------------------------------------------------


class _FakeSupabaseResult:
    def __init__(self, data):
        self.data = data


class _FakeSupabaseQuery:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def or_(self, expr):
        return self

    def eq(self, column, value):
        self._rows = [row for row in self._rows if str(row.get(column)) == str(value)]
        return self

    def execute(self):
        return _FakeSupabaseResult(self._rows)


class _FakeSupabaseClient:
    def __init__(self, table_rows: dict):
        self._table_rows = table_rows

    def table(self, name):
        return _FakeSupabaseQuery(list(self._table_rows.get(name, [])))


def _make_supabase_adapter(table_rows: dict) -> SupabaseAdapter:
    adapter = SupabaseAdapter.__new__(SupabaseAdapter)
    adapter.available = True
    adapter.client = _FakeSupabaseClient(table_rows)
    return adapter


def test_supabase_find_similar_by_brand_matches_alias_and_excludes_other_brand():
    adapter = _make_supabase_adapter(
        {"info_health_food": [DAYAN_INFO_HEALTH_FOOD_ROW, JINHEKANG_INFO_HEALTH_FOOD_ROW]}
    )

    candidates = adapter.find_similar_by_brand(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=3, debug=False
    )

    assert len(candidates) == 1
    assert candidates[0]["name"] == "大研德國極品魚油軟膠囊"
    assert candidates[0]["brand_or_applicant"] == "大研生醫國際股份有限公司"
    assert candidates[0]["source"] == "supabase"
    assert all(c["brand_or_applicant"] != "金禾康生技股份有限公司" for c in candidates)


def test_supabase_get_by_stable_id_fetches_same_product():
    adapter = _make_supabase_adapter(
        {"info_health_food": [DAYAN_INFO_HEALTH_FOOD_ROW, JINHEKANG_INFO_HEALTH_FOOD_ROW]}
    )
    candidates = adapter.find_similar_by_brand(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=3, debug=False
    )
    stable_id = candidates[0]["stable_id"]

    fetched = adapter.get_by_stable_id(stable_id.split(":", 1)[1])

    assert fetched is not None
    assert fetched["product_name"] == "大研德國極品魚油軟膠囊"
    assert fetched["license_no"] == "衛部健食字第A00458號"


# --- Neo4j -------------------------------------------------------------------


class _FakeNeo4jRecord:
    def __init__(self, node: dict):
        self._node = node

    def __getitem__(self, key):
        if key == "p":
            return self._node
        raise KeyError(key)


class _FakeNeo4jSession:
    def __init__(self, nodes):
        self._nodes = nodes

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        rows = self._nodes
        license_no = params.get("license_no")
        if license_no is not None:
            rows = [n for n in rows if n.get("license_no") == license_no]
        limit = params.get("limit")
        if limit is not None:
            rows = rows[:limit]
        return [_FakeNeo4jRecord(n) for n in rows]


class _FakeNeo4jDriver:
    def __init__(self, nodes):
        self._nodes = nodes

    def session(self):
        return _FakeNeo4jSession(self._nodes)


def _make_neo4j_adapter(nodes) -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = True
    adapter.driver = _FakeNeo4jDriver(nodes)
    return adapter


DAYAN_NEO4J_NODE = {
    "license_no": "衛部健食字第A00458號",
    "name": "大研德國極品魚油軟膠囊",
    "applicant": "大研生醫國際股份有限公司",
    "category": "調節血脂",
    "status": "核可",
}

JINHEKANG_NEO4J_NODE = {
    "license_no": "衛部健食字第B00999號",
    "name": "金禾康德國頂級魚油軟膠囊",
    "applicant": "金禾康生技股份有限公司",
    "category": "調節血脂",
    "status": "核可",
}


def test_neo4j_find_similar_by_brand_matches_alias_and_excludes_other_brand():
    adapter = _make_neo4j_adapter([DAYAN_NEO4J_NODE, JINHEKANG_NEO4J_NODE])

    candidates = adapter.find_similar_by_brand(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=3, debug=False
    )

    assert len(candidates) == 1
    assert candidates[0]["name"] == "大研德國極品魚油軟膠囊"
    assert candidates[0]["source"] == "neo4j"
    assert all(c["brand_or_applicant"] != "金禾康生技股份有限公司" for c in candidates)


def test_neo4j_get_by_stable_id_fetches_same_product():
    adapter = _make_neo4j_adapter([DAYAN_NEO4J_NODE, JINHEKANG_NEO4J_NODE])
    candidates = adapter.find_similar_by_brand(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=3, debug=False
    )
    stable_id = candidates[0]["stable_id"]

    fetched = adapter.get_by_stable_id(stable_id.split(":", 1)[1])

    assert fetched is not None
    # get_by_stable_id() 現在回傳跟 Supabase／TFDA adapter 一致的統一 dict
    # 格式（product_name，不是 Neo4j 節點原本的 name 屬性），因為 Neo4j
    # 回傳的 Node 物件不是 dict 的子類別，report_agent.py 的
    # isinstance(found_product, dict) 防呆原本會把整筆資料當空字典丟棄。
    assert dict(fetched).get("product_name") == "大研德國極品魚油軟膠囊"


# --- TFDA ----------------------------------------------------------------


def _make_tfda_adapter(records) -> TfdaAdapter:
    adapter = TfdaAdapter.__new__(TfdaAdapter)
    adapter.available = True
    adapter._records = records
    return adapter


DAYAN_TFDA_RECORD = {
    "許可證字號": "衛部健食字第A00458號",
    "中文品名": "大研德國極品魚油軟膠囊",
    "申請商": "大研生醫國際股份有限公司",
    "保健功效": "調節血脂",
    "保健功效相關成分": "魚油",
    "警語": "",
    "注意事項": "",
    "保健功效宣稱": "",
    "證況": "核可",
    "網址": "",
}

JINHEKANG_TFDA_RECORD = {
    "許可證字號": "衛部健食字第B00999號",
    "中文品名": "金禾康德國頂級魚油軟膠囊",
    "申請商": "金禾康生技股份有限公司",
    "保健功效": "調節血脂",
    "保健功效相關成分": "魚油",
    "警語": "",
    "注意事項": "",
    "保健功效宣稱": "",
    "證況": "核可",
    "網址": "",
}


def test_tfda_find_similar_by_brand_matches_alias_and_excludes_other_brand():
    adapter = _make_tfda_adapter([DAYAN_TFDA_RECORD, JINHEKANG_TFDA_RECORD])

    candidates = adapter.find_similar_by_brand(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=3, debug=False
    )

    assert len(candidates) == 1
    assert candidates[0]["name"] == "大研德國極品魚油軟膠囊"
    assert candidates[0]["source"] == "tfda"
    assert all(c["brand_or_applicant"] != "金禾康生技股份有限公司" for c in candidates)


def test_tfda_get_by_stable_id_fetches_same_product():
    adapter = _make_tfda_adapter([DAYAN_TFDA_RECORD, JINHEKANG_TFDA_RECORD])
    candidates = adapter.find_similar_by_brand(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=3, debug=False
    )
    stable_id = candidates[0]["stable_id"]

    fetched = adapter.get_by_stable_id(stable_id.split(":", 1)[1])

    assert fetched is not None
    assert fetched["product_name"] == "大研德國極品魚油軟膠囊"


def test_no_brand_given_returns_no_candidates():
    """規則 3 的前提：候選搜尋一定要有品牌，不可以在沒有品牌時任意配對品名。"""
    adapter = _make_tfda_adapter([DAYAN_TFDA_RECORD, JINHEKANG_TFDA_RECORD])
    candidates = adapter.find_similar_by_brand(brand_name=None, product_name="德國頂級魚油", max_results=3, debug=False)
    assert candidates == []


# ---------------------------------------------------------------------------
# 服務層：find_similar_brand_candidates／find_product_by_stable_id
# 這裡不 mock adapter（沒有真實網路連線可用時，adapter.available 會是 False，
# 服務層在來源都不可用時應該回傳 not_found，而不是丟例外），只驗證服務層本身
# 「依序嘗試 Supabase → Neo4j → TFDA，第一個有候選的來源就採用」的邏輯與
# find_product_by_stable_id 的 stable_id 前綴分派邏輯。
# ---------------------------------------------------------------------------


class _StubAdapterWithCandidates:
    def __init__(self, candidates):
        self.available = True
        self._candidates = candidates

    def find_similar_by_brand(self, brand_name, product_name, max_results=3, debug=False):
        return self._candidates[:max_results]


class _StubAdapterUnavailable:
    def __init__(self):
        self.available = False

    def find_similar_by_brand(self, *args, **kwargs):
        raise ConnectionError("not connected")


def test_service_find_similar_brand_candidates_uses_first_source_with_candidates(monkeypatch):
    import src.knowledge_retrieval_service as service

    supabase_candidates = [
        {"name": "大研德國極品魚油軟膠囊", "brand_or_applicant": "大研生醫國際股份有限公司", "source": "supabase", "stable_id": "supabase:info_health_food:A00458"}
    ]

    monkeypatch.setattr(service, "SupabaseAdapter", lambda: _StubAdapterWithCandidates(supabase_candidates))
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _StubAdapterUnavailable())
    monkeypatch.setattr(service, "TfdaAdapter", lambda: _StubAdapterUnavailable())

    result = find_similar_brand_candidates(brand_name="大研生醫", product_name="德國頂級魚油", max_results=3)

    assert result["status"] == "found"
    assert result["source"] == "supabase"
    assert result["candidates"] == supabase_candidates


def test_service_find_similar_brand_candidates_falls_back_through_sources(monkeypatch):
    import src.knowledge_retrieval_service as service

    tfda_candidates = [
        {"name": "大研德國極品魚油軟膠囊", "brand_or_applicant": "大研生醫國際股份有限公司", "source": "tfda", "stable_id": "tfda:A00458"}
    ]

    monkeypatch.setattr(service, "SupabaseAdapter", lambda: _StubAdapterUnavailable())
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _StubAdapterUnavailable())
    monkeypatch.setattr(service, "TfdaAdapter", lambda: _StubAdapterWithCandidates(tfda_candidates))

    result = find_similar_brand_candidates(brand_name="大研生醫", product_name="德國頂級魚油", max_results=3)

    assert result["status"] == "found"
    assert result["source"] == "tfda"
    assert result["candidates"] == tfda_candidates


def test_service_find_similar_brand_candidates_no_brand_returns_skipped():
    result = find_similar_brand_candidates(brand_name=None, product_name="德國頂級魚油", max_results=3)
    assert result["status"] == "skipped"
    assert result["candidates"] == []


def test_service_find_product_by_stable_id_dispatches_to_correct_adapter(monkeypatch):
    import src.knowledge_retrieval_service as service

    class _StubAdapterWithProduct:
        def __init__(self, product):
            self.available = True
            self._product = product

        def get_by_stable_id(self, opaque_id):
            return self._product if opaque_id == "info_health_food:A00458" else None

    expected_product = {"product_name": "大研德國極品魚油軟膠囊", "ingredients": ["魚油"]}
    monkeypatch.setattr(service, "SupabaseAdapter", lambda: _StubAdapterWithProduct(expected_product))

    fetched = find_product_by_stable_id("supabase:info_health_food:A00458")

    assert fetched == expected_product


def test_service_find_product_by_stable_id_invalid_format_returns_none():
    assert find_product_by_stable_id("not-a-valid-stable-id") is None
    assert find_product_by_stable_id(None) is None
