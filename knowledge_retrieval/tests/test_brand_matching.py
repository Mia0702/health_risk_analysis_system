"""迴歸測試：指定品牌時，不可以被其他品牌的同名／相似名產品取代。

案例：使用者問「大研生醫德國頂級魚油有哪些成分」，資料庫裡若只查得到
「金禾康德國頂級魚油軟膠囊」，必須拒絕匹配，不可以輸出金禾康的成分、
功效、廠商或使用方式（品牌不同，即使產品名稱相似也必須排除）。

這裡直接對 SupabaseAdapter／TfdaAdapter 的內部搜尋方法做測試，並用假的
Supabase client／假的本地快取取代真正的網路連線，確保測試不需要真實的
資料庫或外部連線就能重現並驗證這個 bug 是否修好。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.supabase_adapter import SupabaseAdapter
from src.adapters.tfda_adapter import TfdaAdapter


# ---------------------------------------------------------------------------
# 假的 Supabase client：模擬「資料庫端的 ILIKE 只依品名過濾，回傳兩個品牌的候選」，
# 用來重現真實的 bug 情境（品牌完全沒有被拿去當查詢/過濾條件）。
# ---------------------------------------------------------------------------


class _FakeSupabaseResult:
    def __init__(self, data):
        self.data = data


class _FakeSupabaseQuery:
    """模擬 PostgREST 的 ilike／or_ 過濾行為（而不是單純的 no-op），
    這樣測試才能真實反映「資料庫端已經依產品名稱過濾」的情境，
    而不是每次都把整張表的所有列都回傳回來。
    """

    def __init__(self, rows):
        self._rows = rows
        self._filters: list[tuple] = []
        self._limit_value: int | None = None

    def select(self, *args, **kwargs):
        return self

    def ilike(self, column, pattern):
        self._filters.append(("ilike", column, pattern))
        return self

    def or_(self, expr):
        self._filters.append(("or", expr))
        return self

    def limit(self, n):
        self._limit_value = n
        return self

    @staticmethod
    def _needle_from_pattern(pattern: str) -> str:
        return pattern.strip("%").lower()

    def _row_matches_ilike(self, row: dict, column: str, pattern: str) -> bool:
        needle = self._needle_from_pattern(pattern)
        return needle in str(row.get(column, "") or "").lower()

    def _row_matches_or(self, row: dict, expr: str) -> bool:
        for condition in expr.split(","):
            column, _, rest = condition.partition(".ilike.")
            if self._row_matches_ilike(row, column, rest):
                return True
        return False

    def execute(self):
        rows = self._rows
        for kind, *rest in self._filters:
            if kind == "ilike":
                column, pattern = rest
                rows = [row for row in rows if self._row_matches_ilike(row, column, pattern)]
            elif kind == "or":
                (expr,) = rest
                rows = [row for row in rows if self._row_matches_or(row, expr)]
        if self._limit_value is not None:
            rows = rows[: self._limit_value]
        return _FakeSupabaseResult(rows)


class _FakeSupabaseClient:
    def __init__(self, table_rows: dict):
        self._table_rows = table_rows

    def table(self, name):
        return _FakeSupabaseQuery(self._table_rows.get(name, []))


def _make_supabase_adapter(table_rows: dict) -> SupabaseAdapter:
    adapter = SupabaseAdapter.__new__(SupabaseAdapter)
    adapter.available = True
    adapter.client = _FakeSupabaseClient(table_rows)
    return adapter


DAYAN_ROW = {
    "product_name": "大研生醫德國頂級魚油",
    "brand": "大研生醫",
    "company": "大研生醫股份有限公司",
    "license_no": "衛部健食字第X00001號",
    "category": "調節血脂",
}

JINHEKANG_ROW = {
    "product_name": "金禾康德國頂級魚油軟膠囊",
    "brand": "金禾康",
    "company": "金禾康生技股份有限公司",
    "license_no": "衛部健食字第X00002號",
    "category": "調節血脂",
}


# --- info_health_food（Supabase 第一張表） -----------------------------------


def test_info_health_food_brand_mismatch_is_rejected():
    """大研生醫 vs 金禾康：即使產品名稱相似，品牌不同必須拒絕匹配。"""
    adapter = _make_supabase_adapter({"info_health_food": [DAYAN_ROW, JINHEKANG_ROW]})

    matches = adapter._search_info_health_food(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=5, debug=False
    )

    assert len(matches) == 1
    assert matches[0]["brand_name"] == "大研生醫"
    assert all(m["brand_name"] != "金禾康" for m in matches)


def test_info_health_food_exact_brand_and_product_match_hits():
    """品牌與產品名稱完全相同：正常命中。"""
    adapter = _make_supabase_adapter({"info_health_food": [DAYAN_ROW, JINHEKANG_ROW]})

    matches = adapter._search_info_health_food(
        brand_name="大研生醫", product_name="大研生醫德國頂級魚油", max_results=5, debug=False
    )

    assert len(matches) == 1
    assert matches[0]["product_name"] == "大研生醫德國頂級魚油"
    assert matches[0]["brand_name"] == "大研生醫"


def test_info_health_food_no_brand_keeps_product_name_only_behavior():
    """未提供品牌：維持原本只依產品名稱搜尋的行為，不做品牌過濾。"""
    adapter = _make_supabase_adapter({"info_health_food": [DAYAN_ROW, JINHEKANG_ROW]})

    matches = adapter._search_info_health_food(
        brand_name=None, product_name="德國頂級魚油", max_results=5, debug=False
    )

    assert len(matches) == 2


def test_info_health_food_all_candidates_excluded_returns_empty():
    """全部候選都因為品牌不符被排除時，回傳空清單（不可以硬塞不相符的資料）。"""
    adapter = _make_supabase_adapter({"info_health_food": [JINHEKANG_ROW]})

    matches = adapter._search_info_health_food(
        brand_name="大研生醫", product_name="德國頂級魚油", max_results=5, debug=False
    )

    assert matches == []


# --- food_registration_records_23（Supabase 第二張表，欄位名稱不同） -----------


DAYAN_REGISTRATION_ROW = {
    "approval_no": "X00001",
    "product_name_zh": "大研生醫德國頂級魚油",
    "product_name_en": None,
    "applicant_name": "大研生醫",
    "ingredients": "FISH BODY OIL;;GELATIN;;",
}

JINHEKANG_REGISTRATION_ROW = {
    "approval_no": "X00002",
    "product_name_zh": "金禾康德國頂級魚油軟膠囊",
    "product_name_en": None,
    "applicant_name": "金禾康",
    "ingredients": "FISH BODY OIL;;SOYBEAN OIL;;",
}


def test_food_registration_brand_mismatch_is_rejected():
    """同樣的品牌排除規則也要套用在 food_registration_records 這張表。"""
    adapter = _make_supabase_adapter(
        {"food_registration_records_23": [DAYAN_REGISTRATION_ROW, JINHEKANG_REGISTRATION_ROW]}
    )

    matches = adapter._search_food_registration(
        brand_name="大研生醫",
        product_name="德國頂級魚油",
        table_name="food_registration_records_23",
        id_column="approval_no",
        max_results=5,
        debug=False,
    )

    assert len(matches) == 1
    assert matches[0]["brand_name"] == "大研生醫"


def test_food_registration_no_brand_keeps_product_name_only_behavior():
    adapter = _make_supabase_adapter(
        {"food_registration_records_23": [DAYAN_REGISTRATION_ROW, JINHEKANG_REGISTRATION_ROW]}
    )

    matches = adapter._search_food_registration(
        brand_name=None,
        product_name="德國頂級魚油",
        table_name="food_registration_records_23",
        id_column="approval_no",
        max_results=5,
        debug=False,
    )

    assert len(matches) == 2


# --- TfdaAdapter（第三順位，本地快取資料，欄位是中文鍵名） ---------------------


def _make_tfda_adapter(records: list) -> TfdaAdapter:
    adapter = TfdaAdapter.__new__(TfdaAdapter)
    adapter.available = True
    adapter._records = records
    return adapter


DAYAN_TFDA_RECORD = {
    "許可證字號": "衛部健食字第X00001號",
    "中文品名": "大研生醫德國頂級魚油",
    "申請商": "大研生醫",
    "保健功效": "調節血脂",
    "保健功效相關成分": "魚油",
    "警語": "",
    "注意事項": "",
    "保健功效宣稱": "",
    "證況": "核可",
    "網址": "",
}

JINHEKANG_TFDA_RECORD = {
    "許可證字號": "衛部健食字第X00002號",
    "中文品名": "金禾康德國頂級魚油軟膠囊",
    "申請商": "金禾康",
    "保健功效": "調節血脂",
    "保健功效相關成分": "魚油",
    "警語": "",
    "注意事項": "",
    "保健功效宣稱": "",
    "證況": "核可",
    "網址": "",
}


def test_tfda_brand_mismatch_is_rejected():
    """TFDA 官方資料一樣要套用品牌排除規則：大研生醫 vs 金禾康必須拒絕匹配。"""
    adapter = _make_tfda_adapter([DAYAN_TFDA_RECORD, JINHEKANG_TFDA_RECORD])

    matches = adapter.find_product(brand_name="大研生醫", product_name="德國頂級魚油", max_results=5, debug=False)

    assert len(matches) == 1
    assert matches[0]["brand_name"] == "大研生醫"
    assert all(m["brand_name"] != "金禾康" for m in matches)


def test_tfda_exact_brand_and_product_match_hits():
    adapter = _make_tfda_adapter([DAYAN_TFDA_RECORD, JINHEKANG_TFDA_RECORD])

    matches = adapter.find_product(
        brand_name="大研生醫", product_name="大研生醫德國頂級魚油", max_results=5, debug=False
    )

    assert len(matches) == 1
    assert matches[0]["product_name"] == "大研生醫德國頂級魚油"


def test_tfda_no_brand_keeps_product_name_only_behavior():
    """未提供品牌：維持原本只依產品名稱搜尋的行為。"""
    adapter = _make_tfda_adapter([DAYAN_TFDA_RECORD, JINHEKANG_TFDA_RECORD])

    matches = adapter.find_product(brand_name=None, product_name="德國頂級魚油", max_results=5, debug=False)

    assert len(matches) == 2


def test_tfda_all_candidates_excluded_returns_empty():
    adapter = _make_tfda_adapter([JINHEKANG_TFDA_RECORD])

    matches = adapter.find_product(brand_name="大研生醫", product_name="德國頂級魚油", max_results=5, debug=False)

    assert matches == []
