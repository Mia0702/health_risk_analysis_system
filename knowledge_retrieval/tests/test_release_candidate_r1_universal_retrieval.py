"""Release Candidate R1 — Universal Response Contract。

這個檔案只測 knowledge_retrieval 層（adapter 的 TFDA Product Registry Sync
欄位映射，以及新增的 resolve_product_identity_universal() 精確／別名感知
產品身分解析），不涉及 line_demo_app 的呈現層／Universal Router（見
line_demo_app/tests/test_release_candidate_universal_response_contract.py）。

沿用 test_neo4j_product_retrieval.py 已建立的既有慣例：用假的 Neo4jAdapter
（`Neo4jAdapter.__new__()` 繞過真正連線）取代真實網路連線，不需要任何真的
Neo4j／Supabase／TFDA 連線帳密。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from src.adapters.neo4j_adapter import Neo4jAdapter
from src import knowledge_retrieval_service as service


# ---------------------------------------------------------------------------
# Section 11：Registry 欄位映射——_build_health_food_product_dict()／
# _build_supplement_product_dict() 必須讀出 TFDA Product Registry Sync 新增
# 的欄位，且舊欄位（url／source_url／category／source_type／source）維持
# 不變、繼續回傳。
# ---------------------------------------------------------------------------


def test_health_food_dict_exposes_registry_fields():
    node = {
        "name": "威望身寶寧",
        "applicant": "維達股份有限公司",
        "license_no": "衛署健食字第A00001號",
        "license_no_normalized": "A00001",
        "record_type": "health_food_permit",
        "status": "核可",
        "status_suffix_raw": None,
        "status_conflict_flag": False,
        "license_category": "健康食品",
        "registration_scope": "全國",
        "name_aliases": ["威望身寶寧舊名"],
        "official_product_url": "https://consumer.fda.gov.tw/Food/InfoHealthFoodDetail.aspx?id=1",
        "official_dataset_url": "https://data.gov.tw/dataset/xxx",
        "official_dataset": "健康食品許可證資料集",
        "snapshot_date": "2026-08-21",
        "url": "https://legacy.example.com/old",
        "source": "legacy_import",
        "source_type": "健康食品（官方核可）",
    }
    result = Neo4jAdapter._build_health_food_product_dict(node, [], [], [])
    assert result["record_type"] == "health_food_permit"
    assert result["license_no_normalized"] == "A00001"
    assert result["status"] == "核可"
    assert result["status_conflict_flag"] is False
    assert result["license_category"] == "健康食品"
    assert result["registration_scope"] == "全國"
    assert result["name_aliases"] == ["威望身寶寧舊名"]
    assert result["official_product_url"].startswith("https://consumer.fda.gov.tw")
    assert result["official_dataset"] == "健康食品許可證資料集"
    assert result["snapshot_date"] == "2026-08-21"
    # 舊欄位仍必須存在，供既有呼叫端 fallback。
    assert result["url"] == "https://legacy.example.com/old"
    assert result["source"] == "legacy_import"
    assert result["source_type"] == "健康食品（官方核可）"


def test_health_food_dict_missing_registry_fields_falls_back_safely():
    """Registry Sync 尚未補上新欄位的舊節點，不得因為缺欄位而拋錯，
    一律安全回傳 None／False，且 record_type 仍 fallback 為既有固定字面值。
    """
    node = {"name": "舊產品", "applicant": "某公司", "license_no": "衛署健食字第Z00000號"}
    result = Neo4jAdapter._build_health_food_product_dict(node, [], [], [])
    assert result["record_type"] == "health_food_permit"
    assert result["status_conflict_flag"] is False
    assert result["name_aliases"] == []
    assert result["official_product_url"] is None
    assert result["url"] is None


def test_supplement_dict_exposes_registry_fields_and_status_conflict():
    node = {
        "name_zh": "維力康膠囊",
        "name_en": None,
        "applicant": "某生技股份有限公司",
        "license_no": 1046037018,
        "record_type": "tablet_capsule_registration",
        "status": "核可",
        "status_suffix_raw": "(本證失效)",
        "status_conflict_flag": True,
        "name_aliases": [],
        "official_product_url": "https://consumer.fda.gov.tw/xxx",
    }
    result = Neo4jAdapter._build_supplement_product_dict(node, [])
    assert result["record_type"] == "tablet_capsule_registration"
    assert result["status"] == "核可"
    assert result["status_suffix_raw"] == "(本證失效)"
    assert result["status_conflict_flag"] is True
    assert result["health_food_permit_number"] is None


def test_read_name_aliases_handles_string_list_and_none():
    assert Neo4jAdapter._read_name_aliases({"name_aliases": None}) == []
    assert Neo4jAdapter._read_name_aliases({"name_aliases": "光泉活菌鮮乳"}) == ["光泉活菌鮮乳"]
    assert Neo4jAdapter._read_name_aliases({"name_aliases": ["別名一", "別名二", ""]}) == ["別名一", "別名二"]
    assert Neo4jAdapter._read_name_aliases({}) == []


# ---------------------------------------------------------------------------
# Section 10-12：resolve_product_identity_universal() Tier 1-8。
#
# 用假的 Neo4jAdapter 子類別（覆寫新增的查詢方法本身，不模擬 Cypher／
# driver／session）驗證 SERVICE 層的分層比對邏輯——這是本輪新增行為的
# 核心，比模擬 Cypher 字串解析更直接、更不容易因為 query 文字格式改變而
# 誤判測試失敗。
# ---------------------------------------------------------------------------


class _FakeUniversalAdapter:
    def __init__(
        self,
        *,
        license_matches=None,
        health_food_candidates=None,
        supplement_candidates=None,
        health_food_aliases=None,
        supplement_aliases=None,
    ):
        self.available = True
        self._license_matches = license_matches or []
        self._health_food_candidates = health_food_candidates or []
        self._supplement_candidates = supplement_candidates or []
        self._health_food_aliases = health_food_aliases or []
        self._supplement_aliases = supplement_aliases or []

    def find_by_exact_license_no(self, license_no, debug=False):
        return self._license_matches

    def find_health_food_candidates_for_exact_match(self, product_name, max_results=20, debug=False):
        return [c for c in self._health_food_candidates if product_name in (c.get("product_name") or "")]

    def find_supplement_candidates_for_exact_match(self, product_name, max_results=20, debug=False):
        return [
            c for c in self._supplement_candidates
            if product_name in (c.get("name_zh") or "") or product_name in (c.get("name_en") or "")
        ]

    def find_health_food_products_with_aliases(self, debug=False):
        return self._health_food_aliases

    def find_supplement_products_with_aliases(self, debug=False):
        return self._supplement_aliases

    # Tier 6 fallback：resolve_product_identity_universal() 找不到任何精確
    # ／別名相符時，會呼叫既有 retrieve_product_info()，那裡面會呼叫這兩個
    # 既有方法——這裡提供空實作，確保 Tier 6 在假 adapter 下乾淨地回傳
    # 「Neo4j 沒有更多候選」，不因為缺少這兩個方法而拋出 AttributeError。
    def find_health_food_product(self, brand_name, product_name, max_results=5, debug=False):
        return []

    def find_supplement_product(self, brand_name, product_name, max_results=5, debug=False):
        return []


def _health_food_product(name, applicant="某公司", license_no="衛署健食字第A00000號", **extra):
    return {
        "record_type": "health_food_permit", "product_name": name, "matched_product_name": name,
        "applicant": applicant, "license_no": license_no, "name_aliases": [], **extra,
    }


def _supplement_product(name_zh, name_en=None, applicant="某公司", license_no="1000000000", **extra):
    return {
        "record_type": "tablet_capsule_registration", "name_zh": name_zh, "name_en": name_en,
        "matched_product_name": name_zh or name_en, "applicant": applicant, "license_no": license_no,
        "name_aliases": [], **extra,
    }


def test_tier1_license_exact_match(monkeypatch):
    match = _supplement_product("大可金納豆軟膠囊", license_no="1046037018")
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _FakeUniversalAdapter(license_matches=[match]))
    result = service.resolve_product_identity_universal(["1046037018"])
    assert result["status"] == "found"
    assert result["match_type"] == "license_exact"
    assert result["product"]["matched_product_name"] == "大可金納豆軟膠囊"


def test_tier2_raw_candidate_exact_name_match_survives_brand_split(monkeypatch):
    """Section 9-10：GPT 把「大可金納豆軟膠囊」拆成 brand=「大可金」／
    product=「納豆軟膠囊」時，只要候選清單裡還保留原始完整字串「大可金
    納豆軟膠囊」，就必須能透過 Tier 2 精確比對找到——不受 CONTAINS＋
    _brand_matches() 否決影響（這裡完全不傳品牌條件）。
    """
    match = _supplement_product("大可金納豆軟膠囊", applicant="大可金股份有限公司")
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(supplement_candidates=[match]),
    )
    result = service.resolve_product_identity_universal(
        ["大可金納豆軟膠囊", "納豆軟膠囊"], brand_hint="大可金",
    )
    assert result["status"] == "found"
    assert result["match_type"] == "name_exact"


def test_tier5_english_name_exact_match(monkeypatch):
    match = _supplement_product("愛智靈軟膠囊食品", name_en="ATTENTIL CAPSULES")
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _FakeUniversalAdapter(supplement_candidates=[match]))
    result = service.resolve_product_identity_universal(["ATTENTIL CAPSULES"])
    assert result["status"] == "found"
    assert result["match_type"] == "english_name_exact"


def test_tier4_alias_exact_match_guangchuan(monkeypatch):
    """Section 12：查「光泉活菌鮮乳」（別名）應透過 alias 找到目前官方
    名稱「光泉活菌牛乳」，match_type 標示為 alias_exact。
    """
    current = _health_food_product(
        "光泉活菌牛乳", applicant="光泉牧場股份有限公司", license_no="衛署健食字第A00138號",
        name_aliases=["光泉活菌鮮乳"],
    )
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_aliases=[current]),
    )
    result = service.resolve_product_identity_universal(["光泉活菌鮮乳"])
    assert result["status"] == "found"
    assert result["match_type"] == "alias_exact"
    assert result["product"]["product_name"] == "光泉活菌牛乳"
    assert result["product"]["license_no"] == "衛署健食字第A00138號"


def test_tier4_alias_ambiguous_when_multiple_products_share_alias(monkeypatch):
    product_a = _health_food_product("產品甲", license_no="衛署健食字第A00001號", name_aliases=["舊名"])
    product_b = _health_food_product("產品乙", license_no="衛署健食字第A00002號", name_aliases=["舊名"])
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_aliases=[product_a, product_b]),
    )
    result = service.resolve_product_identity_universal(["舊名"])
    assert result["status"] == "confirmation_required"
    assert result["product"] is None


def test_multiple_exact_matches_confirmation_required_no_first_result(monkeypatch):
    """Section 10：精確相符仍有多筆時，不得 matches[0]，一律
    confirmation_required，除非品牌可以縮小到唯一一筆。
    """
    product_a = _health_food_product("同名產品", applicant="甲公司", license_no="衛署健食字第A00003號")
    product_b = _health_food_product("同名產品", applicant="乙公司", license_no="衛署健食字第A00004號")
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_candidates=[product_a, product_b]),
    )
    result = service.resolve_product_identity_universal(["同名產品"])
    assert result["status"] == "confirmation_required"
    assert len(result["candidates"]) == 2


def test_brand_hint_narrows_ambiguous_exact_matches_to_unique(monkeypatch):
    """Section 10：品牌只能是輔助訊號，用來在多筆精確相符時縮小範圍，
    縮小後唯一一筆才視為 found；縮小後仍非唯一則維持
    confirmation_required（見上一個測試）。
    """
    product_a = _health_food_product("同名產品", applicant="甲公司", license_no="衛署健食字第A00003號")
    product_b = _health_food_product("同名產品", applicant="乙公司", license_no="衛署健食字第A00004號")
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_candidates=[product_a, product_b]),
    )
    result = service.resolve_product_identity_universal(["同名產品"], brand_hint="甲公司")
    assert result["status"] == "found"
    assert result["product"]["applicant"] == "甲公司"


def test_brand_is_never_a_veto_when_name_already_unique(monkeypatch):
    """Section 10：品牌與申請商不同，但產品名稱已經是唯一精確相符時，
    不得被品牌否決（既有 _brand_matches() 的嚴格全等規則正是舊版
    誤判 not_found 的根因，Universal Retrieval 完全不呼叫它）。
    """
    match = _health_food_product("統一陽光無加糖高纖燕麥穀奶", applicant="統一企業股份有限公司")
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _FakeUniversalAdapter(health_food_candidates=[match]))
    result = service.resolve_product_identity_universal(
        ["統一陽光無加糖高纖燕麥穀奶"], brand_hint="統一",
    )
    assert result["status"] == "found"


def test_not_found_when_nothing_matches(monkeypatch):
    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _FakeUniversalAdapter())
    result = service.resolve_product_identity_universal(["完全不存在的產品名稱"])
    assert result["status"] == "not_found"
    assert result["product"] is None


def test_skipped_when_no_candidates():
    result = service.resolve_product_identity_universal([])
    assert result["status"] == "skipped"


def test_unavailable_when_neo4j_not_connected(monkeypatch):
    class _Unavailable:
        available = False

    monkeypatch.setattr(service, "Neo4jAdapter", lambda: _Unavailable())
    result = service.resolve_product_identity_universal(["某產品"])
    assert result["status"] == "unavailable"


# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance Defect A — Tier 5b：OCR Superstring Recovery。
#
# 真實案例：官方紀錄「台糖精選魚油膠囊」（衛署健食規字第000003號），但圖片
# OCR／語意萃取產出的候選文字是「青蓮 台糖 精選魚油 膠囊」——候選文字本身
# 比官方品名還長、還雜（多了贈品字樣「青蓮」、詞與詞之間多了空白），既有
# Tier 2/3（p.name CONTAINS candidate，要求官方品名包住候選文字）與 Tier 6
# 的既有 CONTAINS 查詢都查不到，回報 not_found，即使官方紀錄確實存在。
# ---------------------------------------------------------------------------


def test_tier5b_ocr_noisy_superstring_candidate_recovers_unique_official_record(monkeypatch):
    official = _health_food_product(
        "台糖精選魚油膠囊", applicant="台灣糖業股份有限公司", license_no="衛署健食規字第000003號",
    )
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_candidates=[official]),
    )
    result = service.resolve_product_identity_universal(
        ["青蓮 台糖 精選魚油 膠囊"], brand_hint="台糖",
    )
    assert result["status"] == "found"
    assert result["match_type"] == "ocr_superstring"
    assert result["product"]["product_name"] == "台糖精選魚油膠囊"
    assert result["product"]["license_no"] == "衛署健食規字第000003號"


def test_tier5b_does_not_trigger_for_single_token_candidate(monkeypatch):
    """候選文字只有一個片段（沒有空白／標點可拆）時，本來就等於完整候選
    字串本身，交給 Tier 2/3／Tier 6 的既有 forward CONTAINS 判斷即可，
    Tier 5b 不需要、也不應該對這種候選重複查詢——即使候選文字本身確實是
    某筆官方品名的雜訊超集合，沒有分隔符號可拆時仍然維持 not_found，是
    這個 token-based 復原機制已知、可接受的邊界（見上方 docstring）。
    """
    official = _health_food_product(
        "台糖精選魚油膠囊", applicant="台灣糖業股份有限公司", license_no="衛署健食規字第000003號",
    )
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_candidates=[official]),
    )
    result = service.resolve_product_identity_universal(["台糖精選魚油膠囊超值組"])
    assert result["status"] == "not_found"


def test_tier5b_multiple_unique_official_records_confirmation_required(monkeypatch):
    """雜訊候選文字裡剛好同時包住兩筆不同的官方紀錄時，不得 matches[0]，
    一律 confirmation_required。
    """
    product_a = _health_food_product("台糖精選魚油膠囊", applicant="台灣糖業股份有限公司", license_no="衛署健食規字第000003號")
    product_b = _health_food_product("台糖精選魚油", applicant="台灣糖業股份有限公司", license_no="衛署健食規字第000099號")
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_candidates=[product_a, product_b]),
    )
    result = service.resolve_product_identity_universal(["青蓮 台糖 精選魚油 膠囊 禮盒"])
    assert result["status"] == "confirmation_required"
    assert result["product"] is None
    assert len(result["candidates"]) == 2


def test_tier5b_short_official_name_not_trusted_as_superstring_evidence(monkeypatch):
    """官方品名正規化後太短（例如只有 2 字的通用字）時，不得單獨當作
    Tier 5b 的可靠依據，避免在任何雜訊文字裡都『碰巧』被包住。
    """
    generic_short_name = _supplement_product("魚油", applicant="某公司")
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(supplement_candidates=[generic_short_name]),
    )
    result = service.resolve_product_identity_universal(["阿舍 魚油 禮盒"])
    assert result["status"] == "not_found"


def test_tier5b_brand_hint_narrows_multiple_superstring_matches_to_unique(monkeypatch):
    product_a = _health_food_product("台糖精選魚油膠囊", applicant="台灣糖業股份有限公司", license_no="衛署健食規字第000003號")
    product_b = _health_food_product("台糖精選魚油膠囊", applicant="其他公司", license_no="衛署健食規字第000088號")
    monkeypatch.setattr(
        service, "Neo4jAdapter",
        lambda: _FakeUniversalAdapter(health_food_candidates=[product_a, product_b]),
    )
    result = service.resolve_product_identity_universal(
        ["青蓮 台糖 精選魚油 膠囊"], brand_hint="台灣糖業股份有限公司",
    )
    assert result["status"] == "found"
    assert result["product"]["applicant"] == "台灣糖業股份有限公司"
