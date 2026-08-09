"""個人化安全設定檔（LINE 個人化安全設定檔 MVP）共用輸入清理函式。

只做純文字清理，不呼叫 LLM、不猜測使用者沒有明確說出的成分或疾病名稱——
使用者輸入什麼就記錄什麼，「無」「沒有」「略過」等詞則視為明確表示這一類
沒有內容。
"""

from __future__ import annotations

import re
import unicodedata

_SPLIT_PATTERN = re.compile(r"[,，、;；\n]+")

_SKIP_TOKENS = {"無", "沒有", "無喔", "沒有喔", "略過", "跳過", "不清楚", "不想填寫"}

MAX_ITEMS_PER_CATEGORY = 20
MAX_ITEM_LENGTH = 50


def parse_profile_list_input(text: str | None) -> list[str]:
    """把使用者針對某一類設定題目輸入的原始文字，清理成字串陣列。

    規則（依需求）：
    1. 支援逗號、頓號、分號、換行分隔。
    2. 移除前後空白。
    3. Unicode NFKC 正規化。
    4. 去除空字串。
    5. 去重但保留原始順序。
    6. 「無」「沒有」「略過」轉成空陣列。
    7. 不使用 LLM 猜測疾病或成分，純字串切割與清理。
    8. 不將使用者沒有明確說出的內容加入設定檔。
    9. 每一類最多保留 20 項。
    10. 單一項目最多 50 字，超過的部分截斷。
    """
    if not isinstance(text, str):
        return []

    normalized_whole = unicodedata.normalize("NFKC", text).strip()
    if not normalized_whole:
        return []
    if normalized_whole in _SKIP_TOKENS:
        return []

    raw_items = _SPLIT_PATTERN.split(normalized_whole)

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_item in raw_items:
        item = unicodedata.normalize("NFKC", raw_item).strip()
        if not item:
            continue
        if item in _SKIP_TOKENS:
            continue
        if len(item) > MAX_ITEM_LENGTH:
            item = item[:MAX_ITEM_LENGTH]
        if item not in seen:
            seen.add(item)
            cleaned.append(item)

    return cleaned[:MAX_ITEMS_PER_CATEGORY]
