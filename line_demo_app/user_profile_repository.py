"""LINE 個人化安全設定檔（user_safety_profiles）資料存取層。

沿用專案既有的 Supabase 連線方式（環境變數 SUPABASE_URL／
SUPABASE_SERVICE_ROLE_KEY，與 knowledge_retrieval/src/adapters/
supabase_adapter.py 相同名稱），不建立第二套設定機制。

所有函式：
- 一律用 line_user_id 精確查詢，並排除 deleted_at 非空的資料列。
- 內部自行 try/except，資料庫失敗時回傳 None／False，絕不讓例外往外拋出，
  避免 LINE webhook 因為個人化設定查詢失敗而整個崩潰。
- 絕對不印出 Supabase 金鑰、完整 LINE user ID 或任何健康資料到 console，
  錯誤訊息只保留例外類型與遮罩後的 user id 片段。
"""

from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime, timezone
from typing import Any

try:
    from app_config import LINE_DEMO_INPUT_DIR  # noqa: F401  # 觸發 app_config 載入 .env 的副作用
except ImportError:
    from .app_config import LINE_DEMO_INPUT_DIR  # noqa: F401

try:
    from supabase import create_client
except ImportError:  # pragma: no cover - 測試/開發環境可能尚未安裝 supabase 套件
    create_client = None  # type: ignore[assignment]

TABLE_NAME = "user_safety_profiles"

_PROJECT_REF_PATTERN = re.compile(r"^https://([a-z0-9]+)\.supabase\.co/?$")

# Onboarding 五步驟＋確認畫面的固定順序，repository 與 main.py 的流程控制共用
# 同一份順序定義，避免兩邊各自維護一份而不同步。
ONBOARDING_STEPS: list[str] = [
    "current_supplements",
    "chronic_conditions",
    "allergies",
    "special_conditions",
    "medication_or_diet_notes",
    "confirmation",
]

PROFILE_LIST_FIELDS: tuple[str, ...] = (
    "current_supplements",
    "chronic_conditions",
    "allergies",
    "special_conditions",
    "medication_or_diet_notes",
)

_client = None
_client_initialized = False


def _mask_user_id(line_user_id: str | None) -> str:
    """記錄錯誤時使用的遮罩過的使用者代碼，絕不可以印出完整 LINE user ID。"""
    if not line_user_id:
        return "(unknown)"
    text = str(line_user_id)
    if len(text) <= 6:
        return "***"
    return f"{text[:4]}***{text[-2:]}"


def _sanitize_error_message(message: str | None, limit: int = 160) -> str:
    """壓縮例外訊息長度、去除換行，降低意外夾帶敏感內容外洩到 log 的風險。
    不得記錄 .details／.hint（可能夾帶實際資料列內容），只取 .message。
    """
    text = str(message or "").replace("\n", " ").replace("\r", " ").strip()
    return text[:limit]


def _log_error(operation: str, line_user_id: str | None, exc: Exception) -> None:
    """安全記錄錯誤：operation、例外類型、Postgres/HTTP 錯誤代碼（若有）、
    經截斷處理的錯誤訊息、遮罩後的使用者代碼。絕不記錄完整 line_user_id、
    draft_profile、健康資料、金鑰或 Authorization header。
    """
    code = getattr(exc, "code", None)
    message = _sanitize_error_message(getattr(exc, "message", None) or str(exc))
    print(
        f"[UserProfileRepository] {operation} 失敗（user={_mask_user_id(line_user_id)}）："
        f"exception={type(exc).__name__} code={code!r} message={message!r}"
    )


def _extract_project_ref(supabase_url: str | None) -> str:
    if not supabase_url:
        return "missing"
    match = _PROJECT_REF_PATTERN.match(supabase_url.strip())
    return match.group(1) if match else "unparseable"


def _classify_supabase_key(key: str | None) -> tuple[str, str | None]:
    """安全判斷金鑰類型與（若可解碼）JWT 的 role claim，絕對不回傳金鑰本身。

    回傳 (key_type, role_claim)：
    - key_type: "missing" / "jwt" / "supabase_secret_key" /
      "supabase_publishable_key" / "unknown"
    - role_claim: 只有 key_type == "jwt" 且成功解碼時才有值
      （例如 "service_role"／"anon"），其餘情況為 None。

    新版 Supabase 金鑰（sb_secret_.../sb_publishable_...）不是 JWT 格式，
    無法、也不需要解碼 role claim；不得因為解不出 JWT 就判定為錯誤。
    """
    if not key:
        return "missing", None

    parts = key.split(".")
    if len(parts) == 3:
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded))
            return "jwt", payload.get("role")
        except Exception:
            return "jwt", None

    if key.startswith("sb_secret_"):
        return "supabase_secret_key", None
    if key.startswith("sb_publishable_"):
        return "supabase_publishable_key", None
    return "unknown", None


def diagnose_connection() -> dict:
    """唯讀診斷：安全回報目前 Supabase 連線設定狀態。

    只回報布林值／類型判斷／project reference／是否成功建立 client，
    絕對不回傳金鑰本身、金鑰片段、Authorization header 或任何資料列內容。
    """
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    legacy_key = os.getenv("SUPABASE_KEY")
    anon_key = os.getenv("SUPABASE_ANON_KEY")

    key_type, role_claim = _classify_supabase_key(supabase_service_role_key)

    return {
        "supabase_url_present": bool(supabase_url),
        "supabase_service_role_key_present": bool(supabase_service_role_key),
        "supabase_key_present": bool(legacy_key),
        "supabase_anon_key_present": bool(anon_key),
        "repository_selected_variable": "SUPABASE_SERVICE_ROLE_KEY" if supabase_service_role_key else None,
        "project_reference": _extract_project_ref(supabase_url),
        "key_type": key_type,
        "key_role_claim": role_claim,
        "client_created": _get_client() is not None,
    }


def _get_client():
    """延遲建立 Supabase client；缺少環境變數或套件時回傳 None，
    由呼叫端自行降級（不得中斷主流程）。

    安全防呆：SUPABASE_SERVICE_ROLE_KEY 若可解碼為 JWT，且 role claim
    不是 "service_role"（例如實際存的是 anon key），一律拒絕建立 client
    並回傳 None，不得用權限不足的金鑰嘗試存取個人化健康設定資料——這樣
    才能在啟動當下就以清楚的診斷訊息失敗，而不是让每個 SELECT／INSERT／
    UPDATE 各自產生一次模糊的 42501 permission denied。
    """
    global _client, _client_initialized
    if _client_initialized:
        return _client
    _client_initialized = True

    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    if not supabase_url or not supabase_key or create_client is None:
        _client = None
        return None

    key_type, role_claim = _classify_supabase_key(supabase_key)
    if key_type == "jwt" and role_claim != "service_role":
        print(
            "[UserProfileRepository] SUPABASE_SERVICE_ROLE_KEY 不是 service_role 金鑰"
            f"（偵測到 role={role_claim!r}），拒絕使用此金鑰存取個人化安全設定資料表。"
            "請確認 .env 的 SUPABASE_SERVICE_ROLE_KEY 是否誤填成 anon 或其他角色的金鑰。"
        )
        _client = None
        return None

    try:
        _client = create_client(supabase_url, supabase_key)
    except Exception as exc:  # pragma: no cover - 連線失敗屬於環境問題
        print("[UserProfileRepository] Supabase 連線失敗：", type(exc).__name__)
        _client = None
    return _client


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_profile(row: dict | None) -> dict | None:
    if not row:
        return None
    profile = dict(row)
    for field in PROFILE_LIST_FIELDS:
        value = profile.get(field)
        if not isinstance(value, list):
            profile[field] = []
    if not isinstance(profile.get("draft_profile"), dict):
        profile["draft_profile"] = {}
    return profile


def get_profile(line_user_id: str) -> dict | None:
    """依 line_user_id 精確查詢一筆未刪除的設定檔；查無資料或查詢失敗都回傳 None。"""
    if not line_user_id:
        return None
    client = _get_client()
    if client is None:
        return None
    try:
        response = (
            client.table(TABLE_NAME)
            .select("*")
            .eq("line_user_id", line_user_id)
            .is_("deleted_at", "null")
            .limit(1)
            .execute()
        )
        rows = response.data or []
        return _row_to_profile(rows[0]) if rows else None
    except Exception as exc:
        _log_error("get_profile", line_user_id, exc)
        return None


def _reset_to_step1(line_user_id: str, operation: str) -> dict | None:
    """開始／重新開始設定流程共用邏輯：清空 draft_profile，狀態設為
    in_progress，從第一步問起。不影響任何已經生效的正式欄位（僅使用者按下
    「確認儲存」才會覆寫正式欄位，見 complete_profile）。
    """
    if not line_user_id:
        return None
    client = _get_client()
    if client is None:
        return None
    try:
        existing = get_profile(line_user_id)
        payload: dict[str, Any] = {
            "onboarding_status": "in_progress",
            "onboarding_step": ONBOARDING_STEPS[0],
            "draft_profile": {},
            "updated_at": _now_iso(),
        }
        if existing:
            response = (
                client.table(TABLE_NAME)
                .update(payload)
                .eq("line_user_id", line_user_id)
                .is_("deleted_at", "null")
                .execute()
            )
        else:
            payload["line_user_id"] = line_user_id
            response = client.table(TABLE_NAME).insert(payload).execute()
        rows = response.data or []
        return _row_to_profile(rows[0]) if rows else get_profile(line_user_id)
    except Exception as exc:
        _log_error(operation, line_user_id, exc)
        return None


def start_onboarding(line_user_id: str) -> dict | None:
    """使用者第一次按下「開始設定」（或加好友歡迎卡片）時呼叫。"""
    return _reset_to_step1(line_user_id, "start_onboarding")


def restart_onboarding(line_user_id: str) -> dict | None:
    """使用者在設定流程進行中選擇「重新填寫」時呼叫，效果與
    start_onboarding() 相同（清空 draft、回到第一步），獨立命名只是為了讓
    呼叫端與 log 訊息更容易分辨呼叫情境。
    """
    return _reset_to_step1(line_user_id, "restart_onboarding")


def update_draft_step(line_user_id: str, step: str, values: list[str]) -> dict | None:
    """把某一步驟的回答（已經過 parse_profile_list_input 清理）存進
    draft_profile，並把 onboarding_step 推進到下一步。
    """
    if not line_user_id or step not in ONBOARDING_STEPS:
        return None
    client = _get_client()
    if client is None:
        return None
    try:
        existing = get_profile(line_user_id)
        draft = dict((existing or {}).get("draft_profile") or {})
        draft[step] = list(values or [])

        current_index = ONBOARDING_STEPS.index(step)
        next_step = (
            ONBOARDING_STEPS[current_index + 1] if current_index + 1 < len(ONBOARDING_STEPS) else "confirmation"
        )

        payload = {
            "draft_profile": draft,
            "onboarding_step": next_step,
            "onboarding_status": "in_progress",
            "updated_at": _now_iso(),
        }
        response = (
            client.table(TABLE_NAME)
            .update(payload)
            .eq("line_user_id", line_user_id)
            .is_("deleted_at", "null")
            .execute()
        )
        rows = response.data or []
        return _row_to_profile(rows[0]) if rows else get_profile(line_user_id)
    except Exception as exc:
        _log_error("update_draft_step", line_user_id, exc)
        return None


def complete_profile(line_user_id: str) -> dict | None:
    """使用者按下「確認儲存」：把 draft_profile 寫入正式欄位並清空 draft，
    設定同意時間與最後檢視時間。
    """
    if not line_user_id:
        return None
    client = _get_client()
    if client is None:
        return None
    try:
        existing = get_profile(line_user_id)
        draft = (existing or {}).get("draft_profile") or {}
        now = _now_iso()
        payload: dict[str, Any] = {field: list(draft.get(field) or []) for field in PROFILE_LIST_FIELDS}
        payload.update(
            {
                "consent_personalization": True,
                "consent_at": now,
                "onboarding_status": "completed",
                "onboarding_step": None,
                "last_reviewed_at": now,
                "draft_profile": {},
                "updated_at": now,
            }
        )
        response = (
            client.table(TABLE_NAME)
            .update(payload)
            .eq("line_user_id", line_user_id)
            .is_("deleted_at", "null")
            .execute()
        )
        rows = response.data or []
        return _row_to_profile(rows[0]) if rows else get_profile(line_user_id)
    except Exception as exc:
        _log_error("complete_profile", line_user_id, exc)
        return None


def _write_onboarding_status(
    line_user_id: str, operation: str, *, onboarding_status: str, consent_personalization: bool | None = None
) -> dict | None:
    """skip_onboarding／cancel_onboarding 共用邏輯：清空 draft_profile，
    寫入指定的 onboarding_status；只有 skip 才會把 consent_personalization
    明確設為 false（cancel 不動 consent_personalization，保留使用者先前
    若已完成過設定的同意狀態）。
    """
    if not line_user_id:
        return None
    client = _get_client()
    if client is None:
        return None
    try:
        existing = get_profile(line_user_id)
        payload: dict[str, Any] = {
            "onboarding_status": onboarding_status,
            "onboarding_step": None,
            "draft_profile": {},
            "updated_at": _now_iso(),
        }
        if consent_personalization is not None:
            payload["consent_personalization"] = consent_personalization
        if existing:
            response = (
                client.table(TABLE_NAME)
                .update(payload)
                .eq("line_user_id", line_user_id)
                .is_("deleted_at", "null")
                .execute()
            )
        else:
            payload["line_user_id"] = line_user_id
            response = client.table(TABLE_NAME).insert(payload).execute()
        rows = response.data or []
        return _row_to_profile(rows[0]) if rows else get_profile(line_user_id)
    except Exception as exc:
        _log_error(operation, line_user_id, exc)
        return None


def skip_onboarding(line_user_id: str) -> dict | None:
    """使用者在加好友歡迎卡片選擇「先略過」：清空 draft_profile，
    onboarding_status 設為 "skipped"，consent_personalization 明確設為
    false（尚未同意套用任何個人化提醒）。之後輸入「個人化設定」仍可重新
    開始完整的五步驟設定流程。
    """
    return _write_onboarding_status(
        line_user_id, "skip_onboarding", onboarding_status="skipped", consent_personalization=False
    )


def cancel_onboarding(line_user_id: str) -> dict | None:
    """使用者在設定流程進行中輸入「取消設定」或按下 profile:cancel：清空
    draft_profile，onboarding_status 改回 "not_started"，回到一般查詢流程。
    不因此把已經完成過的 consent_personalization 改為 false（取消的是這次
    正在進行、尚未儲存的填寫動作，不是撤回先前已生效的同意）。
    """
    return _write_onboarding_status(line_user_id, "cancel_onboarding", onboarding_status="not_started")


def update_profile(line_user_id: str, profile_data: dict) -> dict | None:
    """直接更新已完成設定檔的正式欄位（例如重新跑一次設定流程後的最終寫入）。
    只更新 profile_data 裡實際提供的欄位，不會動到其他欄位。
    """
    if not line_user_id or not isinstance(profile_data, dict):
        return None
    client = _get_client()
    if client is None:
        return None
    try:
        payload: dict[str, Any] = {
            field: list(profile_data[field]) for field in PROFILE_LIST_FIELDS if field in profile_data
        }
        if not payload:
            return get_profile(line_user_id)
        now = _now_iso()
        payload["last_reviewed_at"] = now
        payload["updated_at"] = now
        response = (
            client.table(TABLE_NAME)
            .update(payload)
            .eq("line_user_id", line_user_id)
            .is_("deleted_at", "null")
            .execute()
        )
        rows = response.data or []
        return _row_to_profile(rows[0]) if rows else get_profile(line_user_id)
    except Exception as exc:
        _log_error("update_profile", line_user_id, exc)
        return None


def soft_delete_profile(line_user_id: str) -> bool:
    """軟刪除：deleted_at 設為現在時間，consent_personalization 設回 false。
    刪除後 get_profile() 會因為 deleted_at 非空而查不到這筆資料，
    不會再被任何查詢流程套用。回傳是否刪除成功。
    """
    if not line_user_id:
        return False
    client = _get_client()
    if client is None:
        return False
    try:
        payload = {
            "deleted_at": _now_iso(),
            "consent_personalization": False,
            "updated_at": _now_iso(),
        }
        client.table(TABLE_NAME).update(payload).eq("line_user_id", line_user_id).is_(
            "deleted_at", "null"
        ).execute()
        return True
    except Exception as exc:
        _log_error("soft_delete_profile", line_user_id, exc)
        return False
