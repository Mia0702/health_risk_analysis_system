"""Analysis Context Store：Flex 延伸查詢（postback）用的暫存分析結果。

背景：Product Verification 卡片（product_query／registration_query）之後，
使用者可能想「查看成分風險」「查看資料來源」，這些延伸查詢需要沿用「上一次
分析已經查到的資料」（品牌／品名／已驗證成分／交互作用候選／資料來源），
而不能要求使用者重講一次產品名稱，也不能在 postback 裡直接夾帶這些內容
（analysis_id 必須是不透光的 opaque token，見 main.py 呼叫端）。

比賽／demo 版本用最小可用的記憶體內字典實作，重啟 server 就會清空，
不具備任何永久保存能力；正式環境應改用具備 TTL 的共用儲存（例如 Redis）。

刻意不沿用／不寫入 user_safety_profiles：那張表只負責使用者「自願填寫的
個人化安全設定」（過敏、慢性病、目前使用的保健品等），是持久設定資料，
不是一次性、會過期的分析結果快取，兩者用途完全不同，混用會讓使用者的
個人化設定檔被無關的暫時分析資料污染。
"""

from __future__ import annotations

import time
import uuid

ANALYSIS_CONTEXT_TTL_SECONDS = 15 * 60

# analysis_id -> context dict。純記憶體儲存，見上方模組說明。
_STORE: dict[str, dict] = {}


def _purge_expired(now: float | None = None) -> None:
    """機會性清除已過期項目，避免這個 demo 版字典無限成長。"""
    now = now if now is not None else time.time()
    expired_ids = [analysis_id for analysis_id, entry in _STORE.items() if entry["expires_at"] <= now]
    for analysis_id in expired_ids:
        _STORE.pop(analysis_id, None)


def create_analysis_context(owner_user_id: str | None, **fields) -> str:
    """建立一筆新的分析暫存結果，回傳 opaque 的 analysis_id（UUID4 hex）。

    呼叫端（main.py）負責只放入延伸查詢真正需要的欄位（intent／brand_name／
    product_name／verified_ingredients／product_retrieval_result／
    source_summary／interaction_context 等），不得放入 Supabase service role
    key、完整 LINE user id 以外的其他敏感內容、或任何會被塞進 postback data
    的欄位——這裡只是 server-side 儲存本身，analysis_id 才是唯一會外流到
    LINE 使用者裝置上的識別碼。
    """
    _purge_expired()
    analysis_id = uuid.uuid4().hex
    now = time.time()
    _STORE[analysis_id] = {
        "analysis_id": analysis_id,
        "owner_user_id": owner_user_id,
        "created_at": now,
        "expires_at": now + ANALYSIS_CONTEXT_TTL_SECONDS,
        **fields,
    }
    return analysis_id


def get_analysis_context(analysis_id: str | None, requesting_user_id: str | None) -> dict | None:
    """依 analysis_id 取回暫存結果，只有滿足以下條件才會回傳：

    - analysis_id 存在
    - 尚未過期
    - requesting_user_id 與建立時的 owner_user_id 相符

    找不到／已過期／owner 不符，一律回傳 None（刻意不區分是哪一種原因，
    避免讓使用者從錯誤訊息反推出「這個 id 其實存在，只是不是你的」）。
    """
    if not analysis_id:
        return None
    _purge_expired()
    entry = _STORE.get(analysis_id)
    if entry is None:
        return None
    if entry["expires_at"] <= time.time():
        _STORE.pop(analysis_id, None)
        return None
    if entry.get("owner_user_id") != requesting_user_id:
        return None
    return entry


def _reset_store_for_tests() -> None:
    """僅供測試使用：清空整個記憶體儲存，避免測試之間互相污染。"""
    _STORE.clear()
