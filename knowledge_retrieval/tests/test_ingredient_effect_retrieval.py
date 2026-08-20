"""Phase 2 迴歸測試：Neo4j Ingredient → HAS_EFFECT → Effect Retrieval。

**這些全部是 unit/mock 測試**：用假的 Neo4j driver/session 取代真正的網路
連線（沿用 test_neo4j_product_retrieval.py 已建立的既有慣例），不是真實
Neo4j integration test。真正的 production Neo4j 唯讀驗證另外在完成報告中
記錄（本檔案不做）。

Fixture 資料值取自本輪唯讀盤點對正式 Neo4j 執行以下查詢得到的真實結果
（Golden Ground Truth，非虛構）：

    MATCH (i:Ingredient)-[:HAS_EFFECT]->(e:Effect)
    WHERE i.name CONTAINS '魚油' RETURN i.name, e.name
    → 魚油(EPA/DHA) -> 抑制發炎反應 / 改善心血管健康 / 降低三酸甘油脂（3 筆）

    MATCH (i:Ingredient)-[:HAS_EFFECT]->(e:Effect)
    WHERE toUpper(i.name) CONTAINS 'DHA' RETURN i.name, e.name
    → DHA -> 促進腦部發育 / 維持視力健康（精確節點，2 筆）
    → 魚油(EPA/DHA) -> ...（CONTAINS 額外命中，3 筆，不得與 DHA 節點混用）

    MATCH (i:Ingredient)-[:HAS_EFFECT]->(e:Effect)
    WHERE i.name CONTAINS '紅麴' RETURN i.name, e.name
    → 紅麴 -> 降低低密度膽固醇 / 降低總膽固醇（2 筆）

    MATCH (i:Ingredient)-[:HAS_EFFECT]->(e:Effect)
    WHERE i.name CONTAINS '葉黃素' RETURN i.name, e.name
    → 0 筆（Ingredient 節點本身不存在）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from src.adapters.neo4j_adapter import Neo4jAdapter
from src.knowledge_retrieval_service import retrieve_ingredient_effects


# Golden Ground Truth（見唯讀盤點，模組頂端說明）。
_GRAPH = {
    "DHA": ["促進腦部發育", "維持視力健康"],
    "魚油(EPA/DHA)": ["抑制發炎反應", "改善心血管健康", "降低三酸甘油脂"],
    "紅麴": ["降低低密度膽固醇", "降低總膽固醇"],
}


class _FakeRecord:
    def __init__(self, data: dict):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]


class _FakeIngredientEffectSession:
    """模擬 find_ingredient_effects() 依序嘗試的三種查詢（exact／normalized／
    contains），只依查詢字串本身的特徵字判斷要套用哪一種比對規則，不重新
    實作完整 Cypher 引擎。
    """

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        name = params.get("name", "")
        if "replace(i.name" in query:
            normalized = name.upper().replace(" ", "")
            matches = [
                (ingredient, effects)
                for ingredient, effects in _GRAPH.items()
                if ingredient.upper().replace(" ", "") == normalized
            ]
        elif "CONTAINS $name" in query:
            matches = [
                (ingredient, effects) for ingredient, effects in _GRAPH.items() if name in ingredient
            ]
            matches.sort(key=lambda pair: len(pair[0]))
        else:
            matches = [(ingredient, effects) for ingredient, effects in _GRAPH.items() if ingredient == name]
        # Professor Release A2 Task 15／16：真實 Cypher 查詢改成回傳
        # effect_rows（每筆帶 name／source_type／source_url，見
        # neo4j_adapter.find_ingredient_effects()），這裡的假 session 也要
        # 回傳同樣的形狀；Golden Ground Truth 資料本身沒有記錄
        # source_type／source_url，一律回傳空字串（沿用 production 多數
        # HAS_EFFECT 關係目前也是空字串的真實狀態）。
        return [
            _FakeRecord(
                {
                    "matched_name": ingredient,
                    "effect_rows": [
                        {"name": effect_name, "source_type": "", "source_url": ""} for effect_name in effects
                    ],
                }
            )
            for ingredient, effects in matches
        ]


class _FakeIngredientEffectDriver:
    def session(self):
        return _FakeIngredientEffectSession()


def _connected_adapter() -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = True
    adapter.driver = _FakeIngredientEffectDriver()
    return adapter


# ---------------------------------------------------------------------------
# 測項 1：exact match found → 回傳 effects
# ---------------------------------------------------------------------------


def test_exact_match_found_returns_effects():
    adapter = _connected_adapter()
    result = adapter.find_ingredient_effects("DHA")

    assert result is not None
    assert result["matched_ingredient_name"] == "DHA"
    assert {item["name"] for item in result["effects"]} == {"促進腦部發育", "維持視力健康"}


def test_exact_match_does_not_conflate_dha_with_fish_oil():
    """DHA 精確比對必須只回傳 DHA 節點本身的作用，不得把「魚油(EPA/DHA)」
    的作用一併混進來（那是不同的 Ingredient 節點）。
    """
    adapter = _connected_adapter()
    result = adapter.find_ingredient_effects("DHA")

    names = {item["name"] for item in result["effects"]}
    assert "抑制發炎反應" not in names
    assert "改善心血管健康" not in names


# ---------------------------------------------------------------------------
# 測項：CONTAINS fallback（沿用既有 find_product 系列慣例，非另外發明）
# ---------------------------------------------------------------------------


def test_contains_fallback_finds_fish_oil_by_plain_name():
    """使用者輸入「魚油」，真實節點名稱是「魚油(EPA/DHA)」，必須靠 CONTAINS
    fallback 找到，而不是回傳 not_found。
    """
    adapter = _connected_adapter()
    result = adapter.find_ingredient_effects("魚油")

    assert result is not None
    assert result["matched_ingredient_name"] == "魚油(EPA/DHA)"
    assert {item["name"] for item in result["effects"]} == {"抑制發炎反應", "改善心血管健康", "降低三酸甘油脂"}


def test_exact_match_takes_priority_over_contains():
    """紅麴同時是精確節點名稱，不應該被 CONTAINS 邏輯繞過或改變結果。"""
    adapter = _connected_adapter()
    result = adapter.find_ingredient_effects("紅麴")

    assert result["matched_ingredient_name"] == "紅麴"
    assert {item["name"] for item in result["effects"]} == {"降低低密度膽固醇", "降低總膽固醇"}


# ---------------------------------------------------------------------------
# 測項：normalization（大小寫／非語意性空白）
# ---------------------------------------------------------------------------


def test_normalization_handles_case_and_whitespace():
    adapter = _connected_adapter()
    result = adapter.find_ingredient_effects("dh a")

    assert result is not None
    assert result["matched_ingredient_name"] == "DHA"


# ---------------------------------------------------------------------------
# 測項 6：葉黃素（production 已確認 HAS_EFFECT = 0）→ not found
# ---------------------------------------------------------------------------


def test_ingredient_with_zero_relationships_returns_none():
    adapter = _connected_adapter()
    result = adapter.find_ingredient_effects("葉黃素")
    assert result is None


# ---------------------------------------------------------------------------
# 測項：Neo4j unavailable（adapter.available=False）→ 明確拋出 ConnectionError，
# 由呼叫端（service 層）負責轉成 unavailable，不得直接吃掉錯誤。
# ---------------------------------------------------------------------------


def test_adapter_raises_connection_error_when_unavailable():
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = False
    adapter.driver = None
    with pytest.raises(ConnectionError):
        adapter.find_ingredient_effects("DHA")


# ---------------------------------------------------------------------------
# retrieve_ingredient_effects()（service 層 response contract）
# ---------------------------------------------------------------------------


def test_service_found_status_matches_contract(monkeypatch):
    monkeypatch.setattr(
        "src.knowledge_retrieval_service.Neo4jAdapter", lambda: _connected_adapter()
    )
    result = retrieve_ingredient_effects("DHA")

    assert result["status"] == "found"
    assert result["query_ingredient"] == "DHA"
    assert result["matched_ingredient_name"] == "DHA"
    assert result["effect_count"] == 2
    assert len(result["effects"]) == 2
    assert result["source"] == "neo4j_ingredient_effect"


def test_service_not_found_status_for_missing_ingredient(monkeypatch):
    monkeypatch.setattr(
        "src.knowledge_retrieval_service.Neo4jAdapter", lambda: _connected_adapter()
    )
    result = retrieve_ingredient_effects("葉黃素")

    assert result["status"] == "not_found"
    assert result["matched_ingredient_name"] is None
    assert result["effects"] == []
    assert result["effect_count"] == 0


def test_service_unavailable_status_is_distinct_from_not_found(monkeypatch):
    """Neo4j 本次無法連線時必須回傳 unavailable，不得跟 not_found 混為一談。"""

    class _UnavailableAdapter:
        available = False

    monkeypatch.setattr(
        "src.knowledge_retrieval_service.Neo4jAdapter", lambda: _UnavailableAdapter()
    )
    result = retrieve_ingredient_effects("DHA")

    assert result["status"] == "unavailable"
    assert result["status"] != "not_found"


def test_service_query_error_does_not_crash_and_reports_unavailable(monkeypatch):
    class _BoomAdapter:
        available = True

        def find_ingredient_effects(self, ingredient_name, debug=False):
            raise ConnectionError("Neo4j 連線中斷")

    monkeypatch.setattr(
        "src.knowledge_retrieval_service.Neo4jAdapter", lambda: _BoomAdapter()
    )
    result = retrieve_ingredient_effects("DHA")

    assert result["status"] == "unavailable"


def test_service_does_not_invent_source_fields():
    """沒有真實 source_url／dataset id／official source／evidence level 欄位
    時，不得自行捏造；只回傳固定的技術來源標記。
    """
    result = retrieve_ingredient_effects("")
    assert result["status"] == "not_found"
    assert "source_url" not in result
    assert "dataset_id" not in result
    assert "official_source" not in result
    assert "evidence_level" not in result
    assert result["source"] == "neo4j_ingredient_effect"


def test_service_empty_ingredient_name_short_circuits_to_not_found():
    result = retrieve_ingredient_effects(None)
    assert result["status"] == "not_found"
    assert result["query_ingredient"] is None
