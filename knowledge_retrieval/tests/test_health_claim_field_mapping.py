"""迴歸測試：Supabase／Neo4j／TFDA adapter 統一附加的健康食品欄位。

背景（唯讀資料語意檢查已確認）：
- Neo4j Product 節點的 category 屬性值只有「衛署健食字」「衛署健食規字」
  兩種（已對全部 561 筆節點驗證過），代表的是許可審查法源類別，不是保健
  功效，不得成為官方核准保健功效。
- Supabase info_health_food.category 可能是「調節血脂, 魚油（規格標準）
  -調節血脂」這種混雜成分／規格標準說明的複合字串，只能透過受控白名單
  抽取乾淨的功效類別，不可以把「魚油」「規格標準」等詞誤判為功效。
- TFDA 原始「保健功效」欄位要拆成多個官方功效類別，「保健功效宣稱」欄位
  要完整保留官方原文，兩者不可以混用。
- 健康食品許可證格式除了「衛部/衛署健食字」，也要接受「衛部/衛署健食規字」。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.neo4j_adapter import Neo4jAdapter
from src.adapters.supabase_adapter import (
    extract_approved_health_claim_categories,
    _extract_health_food_permit_number as supabase_extract_permit_number,
)
from src.adapters.tfda_adapter import TfdaAdapter


# ---------------------------------------------------------------------------
# 規則 1／2：Neo4j category（衛署健食字／衛署健食規字）不得成為官方功效。
# ---------------------------------------------------------------------------


class _FakeNeo4jRecord:
    def __init__(self, node: dict):
        self._node = node

    def __getitem__(self, key):
        if key == "p":
            return self._node
        raise KeyError(key)


class _FakeNeo4jSession:
    def __init__(self, nodes: list[dict]):
        self._nodes = nodes

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        license_no = params.get("license_no")
        rows = self._nodes
        if license_no is not None:
            rows = [n for n in rows if n.get("license_no") == license_no]
        limit = params.get("limit")
        if limit is not None:
            rows = rows[:limit]
        return [_FakeNeo4jRecord(n) for n in rows]


class _FakeNeo4jDriver:
    def __init__(self, nodes: list[dict]):
        self._nodes = nodes

    def session(self):
        return _FakeNeo4jSession(self._nodes)


def _make_neo4j_adapter(nodes: list[dict]) -> Neo4jAdapter:
    adapter = Neo4jAdapter.__new__(Neo4jAdapter)
    adapter.available = True
    adapter.driver = _FakeNeo4jDriver(nodes)
    return adapter


def test_neo4j_category_hui_shu_jian_shi_zi_is_not_treated_as_approved_claim():
    """規則：Neo4j category=衛署健食字，不得成為官方功效。"""
    node = {
        "license_no": "衛部健食字第A00235號",
        "name": "測試燕麥飲",
        "applicant": "測試食品股份有限公司",
        "category": "衛署健食字",
        "status": "核可",
    }
    adapter = _make_neo4j_adapter([node])
    fetched = adapter.get_by_stable_id("衛部健食字第A00235號")

    assert fetched is not None
    assert fetched["permit_review_type"] == "衛署健食字"
    assert fetched["approved_health_claim_categories"] == []
    assert fetched["approved_health_claim_text"] == ""
    assert "衛署健食字" not in fetched["approved_health_claim_categories"]


def test_neo4j_category_hui_shu_jian_shi_gui_zi_is_not_treated_as_approved_claim():
    """規則：Neo4j category=衛署健食規字，不得成為官方功效。"""
    node = {
        "license_no": "衛署健食規字第000001號",
        "name": "測試魚油膠囊",
        "applicant": "測試生技股份有限公司",
        "category": "衛署健食規字",
        "status": "核可",
    }
    adapter = _make_neo4j_adapter([node])
    fetched = adapter.get_by_stable_id("衛署健食規字第000001號")

    assert fetched is not None
    assert fetched["permit_review_type"] == "衛署健食規字"
    assert fetched["approved_health_claim_categories"] == []
    assert fetched["approved_health_claim_text"] == ""
    assert "衛署健食規字" not in fetched["approved_health_claim_categories"]


# ---------------------------------------------------------------------------
# 規則 3／4：TFDA 保健功效拆成多個類別；保健功效宣稱進入 approved_health_claim_text。
# ---------------------------------------------------------------------------


def _make_tfda_adapter(records: list[dict]) -> TfdaAdapter:
    adapter = TfdaAdapter.__new__(TfdaAdapter)
    adapter.available = True
    adapter._records = records
    return adapter


def test_tfda_health_claim_splits_into_multiple_categories():
    record = {
        "許可證字號": "衛部健食字第A00237號",
        "中文品名": "測試燕麥片",
        "申請商": "測試食品股份有限公司",
        "類別": "衛署健食字",
        "證況": "核可",
        "保健功效相關成分": "β-聚葡萄糖",
        "保健功效": "調節血脂, 免疫調節",
        "保健功效宣稱": "(一) 調節血脂...(二) 免疫調節...",
        "警語": None,
        "注意事項": None,
        "網址": "",
    }
    adapter = _make_tfda_adapter([record])
    matches = adapter.find_product(brand_name=None, product_name="測試燕麥片", max_results=5)

    assert len(matches) == 1
    assert matches[0]["approved_health_claim_categories"] == ["調節血脂", "免疫調節"]


def test_tfda_health_claim_text_is_kept_as_official_original_text():
    original_claim_text = "(一) 調節血脂\r\n經動物實驗結果：\r\n1.有助於降低血中總膽固醇。"
    record = {
        "許可證字號": "衛部健食字第A00238號",
        "中文品名": "測試滋補飲",
        "申請商": "測試生技股份有限公司",
        "類別": "衛署健食字",
        "證況": "核可",
        "保健功效相關成分": "總多酚",
        "保健功效": "延緩衰老功能",
        "保健功效宣稱": original_claim_text,
        "警語": None,
        "注意事項": None,
        "網址": "",
    }
    adapter = _make_tfda_adapter([record])
    matches = adapter.find_product(brand_name=None, product_name="測試滋補飲", max_results=5)

    assert len(matches) == 1
    # 完整宣稱必須保留官方原文，不得由 AI 擴寫或摘要。
    assert matches[0]["approved_health_claim_text"] == original_claim_text
    # 類別與完整宣稱必須分開，不可以混用。
    assert matches[0]["approved_health_claim_categories"] == ["延緩衰老功能"]


# ---------------------------------------------------------------------------
# 規則 5：Supabase 混合 category 只保留合法功效類別並去重。
# ---------------------------------------------------------------------------


def test_supabase_mixed_category_only_keeps_whitelisted_categories_deduped():
    assert extract_approved_health_claim_categories("調節血脂, 魚油（規格標準）-調節血脂") == ["調節血脂"]
    assert extract_approved_health_claim_categories(
        "調節血脂功能, 紅麴（規格標準）-調節血脂功能"
    ) == ["調節血脂功能"]
    # 魚油、紅麴、膠囊、規格標準、健康食品等不得被當成功效。
    result = extract_approved_health_claim_categories("免疫調節, 護肝")
    assert "魚油" not in result
    assert "紅麴" not in result
    assert "膠囊" not in result
    assert "規格標準" not in result
    assert "健康食品" not in result
    assert result == ["免疫調節", "護肝"]
    # 無法可靠抽取時回傳空陣列。
    assert extract_approved_health_claim_categories("未知的分類文字") == []
    assert extract_approved_health_claim_categories(None) == []


# ---------------------------------------------------------------------------
# 規則 6：衛署健食規字可被辨識為有效健康食品許可證。
# ---------------------------------------------------------------------------


def test_hui_shu_jian_shi_gui_zi_is_recognized_as_valid_permit():
    assert supabase_extract_permit_number("衛署健食規字第000001號") == "衛署健食規字第000001號"
    assert supabase_extract_permit_number("衛署健食規字第 000001 號") == "衛署健食規字第000001號"
    assert supabase_extract_permit_number("衛部健食字第A00458號") == "衛部健食字第A00458號"
    assert supabase_extract_permit_number("衛部健食字第 A00458 號") == "衛部健食字第A00458號"
    assert supabase_extract_permit_number("衛署健食字第A00003號") == "衛署健食字第A00003號"
    # 仍須拒絕：一般食品登錄號、純數字流水號、任意包在固定前後綴的假字號。
    assert supabase_extract_permit_number(1139089269) is None
    assert supabase_extract_permit_number("1139089269") is None
    assert supabase_extract_permit_number("food_registration_records_23:1234") is None
    assert supabase_extract_permit_number("衛部藥製字第12345號") is None
