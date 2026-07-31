"""迴歸測試：TfdaAdapter.find_product() 必須回傳 cache_updated_at，
來源為本地快取檔案的 mtime（規則 4），沒有日期資訊時不得捏造日期。
"""

import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters import tfda_adapter as tfda_adapter_module
from src.adapters.tfda_adapter import TfdaAdapter


def _make_adapter(records: list[dict]) -> TfdaAdapter:
    adapter = TfdaAdapter.__new__(TfdaAdapter)
    adapter.available = True
    adapter._records = records
    return adapter


SAMPLE_RECORD = {
    "許可證字號": "衛部健食字第X00001號",
    "中文品名": "測試健康食品",
    "申請商": "測試品牌",
    "保健功效": "調節血脂",
    "保健功效相關成分": "測試成分",
    "警語": "",
    "注意事項": "",
    "保健功效宣稱": "",
    "證況": "核可",
    "網址": "",
}


def test_find_product_returns_cache_updated_at_from_file_mtime(tmp_path, monkeypatch):
    cache_file = tmp_path / "tfda_cache.json"
    cache_file.write_text("[]", encoding="utf-8")
    fixed_timestamp = datetime(2026, 7, 1, 12, 0, 0).timestamp()
    os.utime(cache_file, (fixed_timestamp, fixed_timestamp))

    monkeypatch.setattr(tfda_adapter_module, "TFDA_CACHE_PATH", cache_file)

    adapter = _make_adapter([SAMPLE_RECORD])
    matches = adapter.find_product(brand_name=None, product_name="測試健康食品", max_results=5, debug=False)

    assert len(matches) == 1
    assert matches[0]["cache_updated_at"] == "2026-07-01"


def test_find_product_does_not_fabricate_date_when_cache_file_missing(tmp_path, monkeypatch):
    """快取檔案不存在時（防呆用，正常情況下 available=True 就代表檔案存在），
    不得捏造日期，只能回傳 None。
    """
    missing_path = tmp_path / "does_not_exist.json"
    monkeypatch.setattr(tfda_adapter_module, "TFDA_CACHE_PATH", missing_path)

    adapter = _make_adapter([SAMPLE_RECORD])
    matches = adapter.find_product(brand_name=None, product_name="測試健康食品", max_results=5, debug=False)

    assert len(matches) == 1
    assert matches[0]["cache_updated_at"] is None
