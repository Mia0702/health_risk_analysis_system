"""把 user_profile_repository 查到的原始設定檔資料列，轉成查詢流程共用的
「profile context」結構。純資料轉換，不做任何資料庫存取，方便獨立測試。

核心原則：只有使用者明確同意（consent_personalization）且已完成設定
（onboarding_status == "completed"）且尚未刪除（deleted_at is null）時，
才可以把這份自願提供的資料套用到查詢流程；尚未完成的 draft_profile
永遠不得套用到風險分析。
"""

from __future__ import annotations

from typing import Any

PROFILE_SOURCE_LABEL = "line_self_reported"

_LIST_FIELDS = (
    "current_supplements",
    "chronic_conditions",
    "allergies",
    "special_conditions",
    "medication_or_diet_notes",
)


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item.strip()]
    return []


def build_user_profile_context(profile: dict | None, fetch_status: str = "ok") -> dict:
    """組出查詢流程共用的 profile context。

    profile 應為 user_profile_repository.get_profile() 的回傳值（可能是
    None，代表查無資料或查詢失敗）。fetch_status 用於區分「本來就沒有
    設定檔」與「資料庫查詢失敗」，供上層決定要不要顯示「目前暫時無法載入
    個人化設定」的降級提示（不屬於需求列出的必要欄位，但不影響必要欄位
    存在，額外欄位僅供降級判斷使用）。
    """
    base = {
        "profile_available": False,
        "profile_source": PROFILE_SOURCE_LABEL,
        "profile_last_reviewed_at": None,
        "current_supplements": [],
        "chronic_conditions": [],
        "allergies": [],
        "special_conditions": [],
        "medication_or_diet_notes": [],
        "profile_fetch_status": fetch_status,
    }

    if not isinstance(profile, dict):
        return base

    if profile.get("deleted_at"):
        return base
    if not profile.get("consent_personalization"):
        return base
    if profile.get("onboarding_status") != "completed":
        return base

    base["profile_available"] = True
    base["profile_last_reviewed_at"] = profile.get("last_reviewed_at")
    for field in _LIST_FIELDS:
        base[field] = _as_list(profile.get(field))

    return base
