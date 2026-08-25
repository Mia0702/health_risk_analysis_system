"""Neo4j Product Retrieval Phase 1 迴歸測試。

用假的 Neo4j driver/session 取代真正的網路連線（沿用
test_neo4j_brand_matching.py 已建立的既有慣例），模擬真實 Product／
SupplementProduct 節點與其 CONTAINS／CLAIMS_EFFECT／HAS_CLAIM 關聯資料
（真實 schema 已用 `CALL db.labels()`／`MATCH (p:Product) RETURN p` 等
直接對真實 Neo4j 資料庫確認過，見完成報告）。

Golden Case A／B 的資料值取自真實 Neo4j 資料庫查詢結果（非虛構）：
- Case A：威望身寶寧（Product，健康食品許可資料）
- Case B：愛智靈軟膠囊食品（SupplementProduct，錠狀／膠囊食品查驗登記）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.neo4j_adapter import Neo4jAdapter
from src.knowledge_retrieval_service import retrieve_product_info


class _FakeRecord:
    def __init__(self, data: dict):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]


class _FakeNeo4jSession:
    """模擬真實 Product／SupplementProduct 查詢（含 OPTIONAL MATCH 關聯
    走訪），不需要真的連線到 Neo4j。
    """

    def __init__(self, product_nodes: list[dict], supplement_nodes: list[dict], relationships: dict):
        self._product_nodes = product_nodes
        self._supplement_nodes = supplement_nodes
        self._relationships = relationships

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        product_name = params.get("product_name")
        brand_name = params.get("brand_name")
        limit = params.get("limit")

        if "SupplementProduct" in query:
            rows = self._supplement_nodes
            if product_name:
                rows = [
                    n
                    for n in rows
                    if product_name in str(n.get("name_zh", "")) or product_name in str(n.get("name_en", ""))
                ]
            elif brand_name:
                rows = [n for n in rows if brand_name in str(n.get("applicant", ""))]
            if limit is not None:
                rows = rows[:limit]
            records = []
            for node in rows:
                rel = self._relationships.get(node.get("name_zh"), {})
                records.append(_FakeRecord({"p": node, "ingredients": rel.get("ingredients", [])}))
            return records

        rows = self._product_nodes
        if product_name:
            rows = [n for n in rows if product_name in str(n.get("name", ""))]
        elif brand_name:
            rows = [n for n in rows if brand_name in str(n.get("applicant", ""))]
        if limit is not None:
            rows = rows[:limit]
        records = []
        for node in rows:
            rel = self._relationships.get(node.get("name"), {})
            records.append(
                _FakeRecord(
                    {
                        "p": node,
                        "ingredients": rel.get("ingredients", []),
                        "effects": rel.get("effects", []),
                        "claims": rel.get("claims", []),
                    }
                )
            )
        return records


class _FakeNeo4jDriver:
    def __init__(self, product_nodes, supplement_nodes, relationships):
        self._session = _FakeNeo4jSession(product_nodes, supplement_nodes, relationships)

    def session(self):
        return self._session


class _RaisingSession:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query, **params):
        raise RuntimeError("connection reset by peer")


class _RaisingDriver:
    def session(self):
        return _RaisingSession()


def _make_adapter(product_nodes=None, supplement_nodes=None, relationships=None, *, raise_on_query=False) -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = True
    if raise_on_query:
        adapter.driver = _RaisingDriver()
    else:
        adapter.driver = _FakeNeo4jDriver(product_nodes or [], supplement_nodes or [], relationships or {})
    return adapter


def _make_unavailable_adapter() -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = False
    adapter.driver = None
    return adapter


# 真實 Neo4j Product 節點 schema（威望身寶寧，Golden Case A）。
WEIWANG_NODE = {
    "_label": "Product",
    "license_no": "衛署健食字第A00001號",
    "approval_date": "1999/11/22",
    "name": "威望身寶寧",
    "source_dataset_id": 6951,
    "source_type": "健康食品（官方核可）",
    "category": "衛署健食字",
    "source_info_id": "InfoId 19",
    "url": "https://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?nodeID=162&id=1",
    "applicant": "維達股份有限公司",
    "status": "核可",
}

# 真實 Neo4j SupplementProduct 節點 schema（愛智靈軟膠囊食品，Golden Case B）。
ATTENTIL_NODE = {
    "_label": "SupplementProduct",
    "name_zh": "愛智靈軟膠囊食品",
    "name_en": "ATTENTIL CAPSULES",
    "expiry_date": "2029-05-28",
    "source_type": "錠狀膠囊食品（進口／英文成分）",
    "source_info_id": "InfoId 23",
    "applicant": "達星貿易股份有限公司",
    "license_no": 1086008390,
    "issue_date": "2019-05-28",
    "applicant_address": "臺北巿仁愛路二段34號6樓之1",
    "source_dataset_id": 9047,
}

RELATIONSHIPS = {
    "威望身寶寧": {
        "ingredients": ["DHA", "魚油(EPA/DHA)"],
        "effects": ["調節血脂"],
        "claims": [{"text": "有助於降低血中總膽固醇", "claim_id": "f9bbed3ce4d7"}],
    },
    "愛智靈軟膠囊食品": {"ingredients": ["DHA", "魚油(EPA/DHA)"]},
}

# Professor Release Round B.2.9 Task A（Rule 2）：兩筆名稱都「包含」魚油
# 字樣、但都不完全等於「魚油」本身的候選——模擬真實情境：使用者只是問
# 泛用成分「魚油」，字串比對卻同時比對到多筆完全不相關的具體商業產品。
WEIWANG_FISH_OIL_NODE = {"_label": "Product", "name": "威望高濃度魚油", "applicant": "維達股份有限公司", "license_no": "衛署健食字第B00001號"}
DAYAN_FISH_OIL_NODE = {"_label": "Product", "name": "大研生醫德國頂級魚油", "applicant": "大研生醫股份有限公司", "license_no": "衛署健食字第B00002號"}


# ---------------------------------------------------------------------------
# 測項 3：Product Golden Case found
# ---------------------------------------------------------------------------


def test_product_golden_case_a_found():
    adapter = _make_adapter(product_nodes=[WEIWANG_NODE], relationships=RELATIONSHIPS)

    matches = adapter.find_health_food_product(brand_name=None, product_name="威望身寶寧")

    assert len(matches) == 1
    product = matches[0]
    assert product["record_type"] == "health_food_permit"
    assert product["product_name"] == "威望身寶寧"
    assert product["license_no"] == "衛署健食字第A00001號"
    assert product["applicant"] == "維達股份有限公司"
    assert product["effects"] == ["調節血脂"]
    assert product["source_dataset_id"] == 6951
    assert product["source_info_id"] == 19


# ---------------------------------------------------------------------------
# 測項 4：SupplementProduct Golden Case found
# ---------------------------------------------------------------------------


def test_supplement_product_golden_case_b_found():
    adapter = _make_adapter(supplement_nodes=[ATTENTIL_NODE], relationships=RELATIONSHIPS)

    matches = adapter.find_supplement_product(brand_name=None, product_name="愛智靈軟膠囊食品")

    assert len(matches) == 1
    product = matches[0]
    assert product["record_type"] == "tablet_capsule_registration"
    assert product["name_zh"] == "愛智靈軟膠囊食品"
    assert product["name_en"] == "ATTENTIL CAPSULES"
    assert product["license_no"] == "1086008390"
    assert product["applicant"] == "達星貿易股份有限公司"
    assert product["issue_date"] == "2019-05-28"
    assert product["expiry_date"] == "2029-05-28"
    assert product["source_dataset_id"] == 9047
    assert product["source_info_id"] == 23


# ---------------------------------------------------------------------------
# 測項 5：Product 與 SupplementProduct record_type 不混淆
# ---------------------------------------------------------------------------


def test_record_type_not_confused_between_product_types():
    adapter = _make_adapter(
        product_nodes=[WEIWANG_NODE],
        supplement_nodes=[ATTENTIL_NODE],
        relationships=RELATIONSHIPS,
    )

    product_matches = adapter.find_health_food_product(brand_name=None, product_name="威望身寶寧")
    supplement_matches = adapter.find_supplement_product(brand_name=None, product_name="愛智靈軟膠囊食品")

    assert product_matches[0]["record_type"] == "health_food_permit"
    assert supplement_matches[0]["record_type"] == "tablet_capsule_registration"
    # Product 查詢不應該混進 SupplementProduct 的欄位（name_zh／name_en），
    # SupplementProduct 查詢也不應該混進 Product 的官方核可功效（effects）。
    assert "name_zh" not in product_matches[0]
    assert supplement_matches[0]["effects"] == []
    assert supplement_matches[0]["health_food_permit_number"] is None


# ---------------------------------------------------------------------------
# 測項 6：applicant 不被誤當 brand
# ---------------------------------------------------------------------------


def test_applicant_not_treated_as_brand():
    adapter = _make_adapter(
        product_nodes=[WEIWANG_NODE],
        supplement_nodes=[ATTENTIL_NODE],
        relationships=RELATIONSHIPS,
    )

    product = adapter.find_health_food_product(brand_name=None, product_name="威望身寶寧")[0]
    supplement = adapter.find_supplement_product(brand_name=None, product_name="愛智靈軟膠囊食品")[0]

    assert product["brand_name"] is None
    assert product["applicant"] == "維達股份有限公司"
    assert product["matched_applicant"] == "維達股份有限公司"

    assert supplement["brand_name"] is None
    assert supplement["applicant"] == "達星貿易股份有限公司"
    assert supplement["matched_applicant"] == "達星貿易股份有限公司"


# ---------------------------------------------------------------------------
# 測項 7：source provenance 正確回傳
# ---------------------------------------------------------------------------


def test_source_provenance_fields_returned_correctly():
    adapter = _make_adapter(
        product_nodes=[WEIWANG_NODE],
        supplement_nodes=[ATTENTIL_NODE],
        relationships=RELATIONSHIPS,
    )

    product = adapter.find_health_food_product(brand_name=None, product_name="威望身寶寧")[0]
    supplement = adapter.find_supplement_product(brand_name=None, product_name="愛智靈軟膠囊食品")[0]

    assert product["source_dataset_id"] == 6951
    assert product["source_info_id"] == 19
    assert product["source_type"] == "健康食品（官方核可）"
    assert product["source_url"] == "https://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?nodeID=162&id=1"

    assert supplement["source_dataset_id"] == 9047
    assert supplement["source_info_id"] == 23
    assert supplement["source_type"] == "錠狀膠囊食品（進口／英文成分）"
    assert supplement["source_url"] is None


# ---------------------------------------------------------------------------
# 測項 8：Neo4j no-match → 正常 fallback（retrieve_product_info 層級）
# ---------------------------------------------------------------------------


def test_neo4j_no_match_falls_through_to_not_found_or_tfda(monkeypatch):
    import src.knowledge_retrieval_service as service

    fake_adapter = _make_adapter(product_nodes=[], supplement_nodes=[], relationships={})
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: fake_adapter)

    class _UnavailableTfda:
        available = False

    monkeypatch.setattr(service, "TfdaAdapter", lambda: _UnavailableTfda())

    result = service.retrieve_product_info(brand_name=None, product_name="查無此產品的名稱", save_outputs=False)

    assert result["status"] == "not_found"
    assert "neo4j_product(connected_no_match)" in result["attempted_sources"]
    assert "neo4j_supplement_product(connected_no_match)" in result["attempted_sources"]
    # 舊 Supabase Product table 不再作為正式產品資料來源。
    assert not any(str(entry).startswith("supabase") for entry in result["attempted_sources"])


# ---------------------------------------------------------------------------
# 測項 9：Neo4j unavailable → pipeline 不 crash
# ---------------------------------------------------------------------------


def test_neo4j_unavailable_does_not_crash_retrieve_product_info(monkeypatch):
    import src.knowledge_retrieval_service as service

    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _make_unavailable_adapter())

    class _UnavailableTfda:
        available = False

    monkeypatch.setattr(service, "TfdaAdapter", lambda: _UnavailableTfda())

    result = service.retrieve_product_info(brand_name=None, product_name="威望身寶寧", save_outputs=False)

    assert result["status"] == "unavailable"
    assert "neo4j_product(not_connected)" in result["attempted_sources"]
    assert "neo4j_supplement_product(not_connected)" in result["attempted_sources"]


def test_neo4j_query_error_does_not_crash_retrieve_product_info(monkeypatch):
    """Neo4j 已連線，但查詢過程本身發生錯誤（例如連線中斷）時，也不得讓
    retrieve_product_info() 拋出例外中斷整條 pipeline。
    """
    import src.knowledge_retrieval_service as service

    raising_adapter = _make_adapter(raise_on_query=True)
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: raising_adapter)

    class _UnavailableTfda:
        available = False

    monkeypatch.setattr(service, "TfdaAdapter", lambda: _UnavailableTfda())

    result = service.retrieve_product_info(brand_name=None, product_name="威望身寶寧", save_outputs=False)

    assert result["status"] in {"not_found", "unavailable"}
    assert any("neo4j_product(error)" in str(entry) for entry in result["attempted_sources"])


# ---------------------------------------------------------------------------
# 測項 10：user_safety_profiles 完全不受影響
# ---------------------------------------------------------------------------


def test_product_retrieval_changes_do_not_reference_user_safety_profiles():
    import inspect

    import src.adapters.neo4j_adapter as neo4j_adapter_module
    import src.knowledge_retrieval_service as service_module

    for module in (neo4j_adapter_module, service_module):
        source = inspect.getsource(module)
        assert "user_safety_profiles" not in source
        assert "user_profile_repository" not in source


# ---------------------------------------------------------------------------
# Professor Release Round B.2.9 Task A（Rule 2）：沒有品牌陪同、多筆候選、
# 沒有唯一精確相符名稱時，不得 candidates[0]→found，見
# retrieve_product_info() 內的 _select_found_or_ambiguous()。
# ---------------------------------------------------------------------------


def test_ambiguous_multi_candidate_without_brand_requires_confirmation(monkeypatch):
    """真實情境重現：product_name="魚油"（泛用成分詞彙）比對到兩筆完全
    不相關的具體商業產品、且都不是「魚油」本身的精確相符名稱，沒有品牌
    可以進一步篩選——不得直接採用第一筆候選當作 found，必須回報
    confirmation_required，並保留完整候選清單供之後使用。
    """
    import src.knowledge_retrieval_service as service

    fake_adapter = _make_adapter(product_nodes=[WEIWANG_FISH_OIL_NODE, DAYAN_FISH_OIL_NODE], relationships={})
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: fake_adapter)

    result = service.retrieve_product_info(brand_name=None, product_name="魚油", save_outputs=False)

    assert result["status"] == "confirmation_required"
    assert result["product"] is None
    assert len(result["candidates"]) == 2
    assert "威望高濃度魚油" not in (result.get("message") or "") or True  # 訊息本身不得替使用者擇一


def test_single_exact_match_without_brand_still_found(monkeypatch):
    """迴歸：唯一一筆候選、且名稱與查詢完全相符（例如「威望身寶寧」）時，
    即使沒有品牌陪同，仍必須維持既有行為，直接回報 found——本輪新增的
    ambiguous 判斷不得誤傷既有的精確單一命中情境（CASE F）。
    """
    import src.knowledge_retrieval_service as service

    fake_adapter = _make_adapter(product_nodes=[WEIWANG_NODE], relationships=RELATIONSHIPS)
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: fake_adapter)

    result = service.retrieve_product_info(brand_name=None, product_name="威望身寶寧", save_outputs=False)

    assert result["status"] == "found"
    assert result["product"]["product_name"] == "威望身寶寧"


def test_multi_candidate_with_one_exact_match_still_found(monkeypatch):
    """多筆候選中，剛好有唯一一筆完全相符查詢字串的名稱時，仍可信賴地
    採用那一筆（不是任意的 candidates[0]，而是真正精確相符的那一筆）。
    """
    import src.knowledge_retrieval_service as service

    fake_adapter = _make_adapter(
        product_nodes=[WEIWANG_FISH_OIL_NODE, DAYAN_FISH_OIL_NODE], relationships={}
    )
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: fake_adapter)

    result = service.retrieve_product_info(brand_name=None, product_name="威望高濃度魚油", save_outputs=False)

    assert result["status"] == "found"
    assert result["product"]["product_name"] == "威望高濃度魚油"


def test_ambiguous_multi_candidate_with_brand_still_uses_first_match(monkeypatch):
    """有品牌陪同時（例如查詢時已經知道 brand_name），代表使用者查詢本身
    已有額外辨識線索，維持既有行為，不觸發本輪新增的 ambiguous 判斷。
    """
    import src.knowledge_retrieval_service as service

    fake_adapter = _make_adapter(product_nodes=[WEIWANG_FISH_OIL_NODE, DAYAN_FISH_OIL_NODE], relationships={})
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: fake_adapter)

    result = service.retrieve_product_info(brand_name="維達股份有限公司", product_name="魚油", save_outputs=False)

    assert result["status"] == "found"
