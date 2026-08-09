"""測試 user_profile_repository.py：LINE 個人化安全設定檔資料存取層。

使用假的 Supabase client（純記憶體模擬 table().select()/.insert()/.update()/
.eq()/.is_()/.execute()），不連真實資料庫，驗證每個 repository 方法的行為，
以及資料庫失敗時不會讓例外往外拋出。
"""

import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import user_profile_repository as repo
from profile_context import build_user_profile_context


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, table, op, payload=None):
        self._table = table
        self.op = op
        self.payload = payload
        self.filters: dict = {}
        self._limit = None

    def eq(self, col, val):
        self.filters[col] = ("eq", val)
        return self

    def is_(self, col, val):
        self.filters[col] = ("is", val)
        return self

    def select(self, cols="*"):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def execute(self):
        return self._table._execute(self)


class _FakeTable:
    def __init__(self):
        self.rows: list[dict] = []
        self._next_id = 1

    def select(self, cols="*"):
        return _FakeQuery(self, "select")

    def insert(self, payload):
        return _FakeQuery(self, "insert", payload)

    def update(self, payload):
        return _FakeQuery(self, "update", payload)

    def _match(self, filters):
        matched = []
        for row in self.rows:
            ok = True
            for col, (kind, val) in filters.items():
                if kind == "eq" and row.get(col) != val:
                    ok = False
                if kind == "is" and val == "null" and row.get(col) is not None:
                    ok = False
            if ok:
                matched.append(row)
        return matched

    def _execute(self, query: _FakeQuery):
        if query.op == "insert":
            row = dict(query.payload)
            row.setdefault("id", self._next_id)
            self._next_id += 1
            row.setdefault("draft_profile", {})
            for field in repo.PROFILE_LIST_FIELDS:
                row.setdefault(field, [])
            row.setdefault("deleted_at", None)
            row.setdefault("consent_personalization", False)
            self.rows.append(row)
            return _FakeResult([row])

        matched = self._match(query.filters)
        if query.op == "select":
            result = matched[: query._limit] if query._limit else matched
            return _FakeResult(result)
        if query.op == "update":
            for row in matched:
                row.update(query.payload)
            return _FakeResult(matched)
        return _FakeResult([])


class _FakeClient:
    def __init__(self):
        self._table = _FakeTable()

    def table(self, name):
        return self._table


class _RaisingClient:
    """模擬 Supabase 連線本身可以建立，但每次查詢都會丟例外（例如資料庫
    暫時不可用），用來驗證 repository 不會讓例外往外拋出。
    """

    def table(self, name):
        raise RuntimeError("simulated database outage")


def _patch_client(monkeypatch, client):
    monkeypatch.setattr(repo, "_get_client", lambda: client)


# ---------------------------------------------------------------------------
# 測項 1～6：Repository
# ---------------------------------------------------------------------------


def test_new_user_can_start_onboarding(monkeypatch):
    client = _FakeClient()
    _patch_client(monkeypatch, client)

    profile = repo.start_onboarding("U_new_user")

    assert profile is not None
    assert profile["onboarding_status"] == "in_progress"
    assert profile["onboarding_step"] == repo.ONBOARDING_STEPS[0]
    assert profile["draft_profile"] == {}


def test_draft_step_can_be_saved(monkeypatch):
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_draft")

    profile = repo.update_draft_step("U_draft", "current_supplements", ["紅麴", "葉黃素"])

    assert profile["draft_profile"]["current_supplements"] == ["紅麴", "葉黃素"]
    assert profile["onboarding_step"] == "chronic_conditions"


def test_draft_is_cleared_after_completion(monkeypatch):
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_complete")
    repo.update_draft_step("U_complete", "current_supplements", ["紅麴"])
    repo.update_draft_step("U_complete", "chronic_conditions", ["高血壓"])
    repo.update_draft_step("U_complete", "allergies", ["魚類"])
    repo.update_draft_step("U_complete", "special_conditions", [])
    repo.update_draft_step("U_complete", "medication_or_diet_notes", ["低鈉飲食"])

    profile = repo.complete_profile("U_complete")

    assert profile["draft_profile"] == {}
    assert profile["onboarding_status"] == "completed"
    assert profile["onboarding_step"] is None
    assert profile["current_supplements"] == ["紅麴"]
    assert profile["chronic_conditions"] == ["高血壓"]
    assert profile["allergies"] == ["魚類"]
    assert profile["medication_or_diet_notes"] == ["低鈉飲食"]
    assert profile["consent_personalization"] is True
    assert profile["consent_at"] is not None


def test_profile_not_applied_when_not_consented(monkeypatch):
    """未完成設定（尚未按下確認儲存）時，build_user_profile_context() 不得
    套用任何 draft 內容。
    """
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_in_progress")
    repo.update_draft_step("U_in_progress", "current_supplements", ["紅麴"])

    profile = repo.get_profile("U_in_progress")
    context = build_user_profile_context(profile)

    assert context["profile_available"] is False
    assert context["current_supplements"] == []


def test_deleted_profile_cannot_be_read(monkeypatch):
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_deleted")
    repo.update_draft_step("U_deleted", "current_supplements", ["紅麴"])
    repo.update_draft_step("U_deleted", "chronic_conditions", [])
    repo.update_draft_step("U_deleted", "allergies", [])
    repo.update_draft_step("U_deleted", "special_conditions", [])
    repo.update_draft_step("U_deleted", "medication_or_diet_notes", [])
    repo.complete_profile("U_deleted")

    deleted = repo.soft_delete_profile("U_deleted")
    profile_after_delete = repo.get_profile("U_deleted")

    assert deleted is True
    assert profile_after_delete is None


def test_database_error_does_not_crash_webhook(monkeypatch):
    """資料庫查詢／寫入失敗時，所有 repository 函式都必須回傳安全的預設值
    （None／False），不得讓例外往外拋出。
    """
    _patch_client(monkeypatch, _RaisingClient())

    assert repo.get_profile("U_broken") is None
    assert repo.start_onboarding("U_broken") is None
    assert repo.restart_onboarding("U_broken") is None
    assert repo.update_draft_step("U_broken", "current_supplements", ["紅麴"]) is None
    assert repo.complete_profile("U_broken") is None
    assert repo.skip_onboarding("U_broken") is None
    assert repo.cancel_onboarding("U_broken") is None
    assert repo.update_profile("U_broken", {"current_supplements": ["紅麴"]}) is None
    assert repo.soft_delete_profile("U_broken") is False


# ---------------------------------------------------------------------------
# skip_onboarding／cancel_onboarding／restart_onboarding：狀態區分
# ---------------------------------------------------------------------------


def test_skip_onboarding_sets_skipped_status_and_consent_false(monkeypatch):
    """profile:skip（加好友歡迎卡片的「先略過」）必須設定 onboarding_status
    ="skipped"（不是 "not_started"），且明確把 consent_personalization 設為
    false。
    """
    client = _FakeClient()
    _patch_client(monkeypatch, client)

    profile = repo.skip_onboarding("U_skip")

    assert profile["onboarding_status"] == "skipped"
    assert profile["consent_personalization"] is False
    assert profile["draft_profile"] == {}


def test_cancel_onboarding_sets_not_started_status(monkeypatch):
    """「取消設定」／profile:cancel 必須設定 onboarding_status="not_started"
    （與 skip 的 "skipped" 不同），且不強制把 consent_personalization 改掉。
    """
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_cancel")
    repo.update_draft_step("U_cancel", "current_supplements", ["紅麴"])

    profile = repo.cancel_onboarding("U_cancel")

    assert profile["onboarding_status"] == "not_started"
    assert profile["onboarding_step"] is None
    assert profile["draft_profile"] == {}


def test_cancel_onboarding_does_not_revoke_existing_consent(monkeypatch):
    """取消這次「重新填寫」的動作，不得撤回使用者先前已經確認儲存過的同意。"""
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_recancel")
    for step in repo.ONBOARDING_STEPS[:5]:
        repo.update_draft_step("U_recancel", step, [])
    repo.complete_profile("U_recancel")

    # 使用者之後又輸入「重新填寫」，填了一半又「取消設定」。
    repo.restart_onboarding("U_recancel")
    profile = repo.cancel_onboarding("U_recancel")

    assert profile["onboarding_status"] == "not_started"
    assert profile["consent_personalization"] is True


def test_restart_onboarding_resets_draft_and_step(monkeypatch):
    client = _FakeClient()
    _patch_client(monkeypatch, client)
    repo.start_onboarding("U_restart")
    repo.update_draft_step("U_restart", "current_supplements", ["紅麴"])

    profile = repo.restart_onboarding("U_restart")

    assert profile["onboarding_status"] == "in_progress"
    assert profile["onboarding_step"] == repo.ONBOARDING_STEPS[0]
    assert profile["draft_profile"] == {}


def test_get_client_returns_none_without_env(monkeypatch):
    """完全沒有設定 Supabase 環境變數時，_get_client() 回傳 None，
    所有 repository 函式因此回傳安全預設值，不得拋出例外。
    """
    monkeypatch.setattr(repo, "_client_initialized", False)
    monkeypatch.setattr(repo, "_client", None)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    assert repo.get_profile("U_no_env") is None


# ---------------------------------------------------------------------------
# P0 Runtime 修正：安全判斷金鑰角色，拒絕使用非 service_role 的金鑰
# （根因為 .env 的 SUPABASE_SERVICE_ROLE_KEY 實際存的是 anon 角色的 JWT）。
# ---------------------------------------------------------------------------


def _fake_jwt(role: str | None) -> str:
    """組出一個「格式正確但未簽章」的假 JWT，只用來測試 _classify_supabase_key()
    的 role claim 解析邏輯，不含任何真實金鑰內容。
    """
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).decode().rstrip("=")
    payload_dict = {"iss": "supabase"}
    if role is not None:
        payload_dict["role"] = role
    payload = base64.urlsafe_b64encode(json.dumps(payload_dict).encode()).decode().rstrip("=")
    return f"{header}.{payload}.fakesignature"


def test_classify_key_detects_service_role_jwt():
    key_type, role = repo._classify_supabase_key(_fake_jwt("service_role"))
    assert key_type == "jwt"
    assert role == "service_role"


def test_classify_key_detects_anon_jwt():
    key_type, role = repo._classify_supabase_key(_fake_jwt("anon"))
    assert key_type == "jwt"
    assert role == "anon"


def test_classify_key_handles_missing_key():
    assert repo._classify_supabase_key(None) == ("missing", None)
    assert repo._classify_supabase_key("") == ("missing", None)


def test_classify_key_handles_new_format_secret_key_without_forcing_jwt_decode():
    """新版非 JWT 的 Supabase secret key（sb_secret_...）不得被強制當成 JWT
    解碼失敗而誤判為錯誤，只能安全判斷金鑰類型。
    """
    key_type, role = repo._classify_supabase_key("sb_secret_abcdefghijklmnop")
    assert key_type == "supabase_secret_key"
    assert role is None


def test_get_client_rejects_anon_role_key(monkeypatch):
    """P0 根因迴歸測試：SUPABASE_SERVICE_ROLE_KEY 若解碼出來的 role 是 "anon"
    （不是 "service_role"），_get_client() 必須直接回傳 None（拒絕連線），
    不得建立一個權限不足、之後每次查詢才各自失敗的 client。
    """
    monkeypatch.setattr(repo, "_client_initialized", False)
    monkeypatch.setattr(repo, "_client", None)
    monkeypatch.setenv("SUPABASE_URL", "https://fakeproject.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", _fake_jwt("anon"))

    client = repo._get_client()

    assert client is None


def test_get_client_accepts_service_role_key(monkeypatch):
    """反例：role 正確是 "service_role" 時，仍應正常嘗試建立 client
    （這裡再 monkeypatch create_client 避免真的連線出去）。
    """
    monkeypatch.setattr(repo, "_client_initialized", False)
    monkeypatch.setattr(repo, "_client", None)
    monkeypatch.setenv("SUPABASE_URL", "https://fakeproject.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", _fake_jwt("service_role"))
    monkeypatch.setattr(repo, "create_client", lambda url, key: "FAKE_CLIENT_INSTANCE")

    client = repo._get_client()

    assert client == "FAKE_CLIENT_INSTANCE"


def test_extract_project_ref_from_url():
    assert repo._extract_project_ref("https://abcdefghijk.supabase.co") == "abcdefghijk"
    assert repo._extract_project_ref(None) == "missing"
    assert repo._extract_project_ref("not-a-valid-url") == "unparseable"


def test_diagnose_connection_never_leaks_key_content(monkeypatch):
    """diagnose_connection() 的輸出裡，不得出現金鑰本身的任何片段。"""
    monkeypatch.setattr(repo, "_client_initialized", False)
    monkeypatch.setattr(repo, "_client", None)
    fake_key = _fake_jwt("service_role")
    monkeypatch.setenv("SUPABASE_URL", "https://abcdefghijk.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", fake_key)
    monkeypatch.setattr(repo, "create_client", lambda url, key: "FAKE_CLIENT_INSTANCE")

    diagnosis = repo.diagnose_connection()

    assert diagnosis["project_reference"] == "abcdefghijk"
    assert diagnosis["key_type"] == "jwt"
    assert diagnosis["key_role_claim"] == "service_role"
    assert diagnosis["client_created"] is True
    serialized = json.dumps(diagnosis)
    assert fake_key not in serialized
    assert fake_key.split(".")[1] not in serialized
