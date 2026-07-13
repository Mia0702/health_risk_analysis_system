from __future__ import annotations

import copy
import shutil
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

try:
    from .app_config import LINE_DEMO_INPUT_DIR
except ImportError:
    from app_config import LINE_DEMO_INPUT_DIR


SESSION_TTL_MINUTES = 10
COMPLETED_SESSION_RETENTION_MINUTES = 10
MAX_IMAGES_PER_SESSION = 5
MAX_TEXT_MESSAGES_PER_SESSION = 3
MAX_AUDIO_PER_SESSION = 1
MAX_LINKS_PER_SESSION = 3

SESSION_INPUT_ROOT = LINE_DEMO_INPUT_DIR / "sessions"
SESSION_INPUT_ROOT.mkdir(parents=True, exist_ok=True)


class SessionLimitError(ValueError):
    def __init__(self, input_type: str, limit: int, message: str):
        super().__init__(message)
        self.input_type = input_type
        self.limit = limit


class SessionStateError(RuntimeError):
    pass


class SessionStore(Protocol):
    """Storage boundary that can later be implemented with Redis or a database."""

    def get(self, user_id: str) -> dict | None: ...
    def set(self, user_id: str, session: dict) -> None: ...
    def delete(self, user_id: str) -> dict | None: ...
    def items(self) -> list[tuple[str, dict]]: ...


class InMemorySessionStore:
    def __init__(self, sessions: dict[str, dict] | None = None):
        self.sessions = sessions if sessions is not None else {}

    def get(self, user_id: str) -> dict | None:
        return self.sessions.get(user_id)

    def set(self, user_id: str, session: dict) -> None:
        self.sessions[user_id] = session

    def delete(self, user_id: str) -> dict | None:
        return self.sessions.pop(user_id, None)

    def items(self) -> list[tuple[str, dict]]:
        return list(self.sessions.items())


ACTIVE_SESSIONS: dict[str, dict] = {}
_STORE: SessionStore = InMemorySessionStore(ACTIVE_SESSIONS)
_LOCK = threading.RLock()
_EXPIRY_TIMERS: dict[str, threading.Timer] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _copy(session: dict | None) -> dict | None:
    return copy.deepcopy(session) if session is not None else None


def _new_session(user_id: str) -> dict:
    timestamp = _iso()
    return {
        "session_id": uuid.uuid4().hex,
        "user_id": user_id,
        "status": "collecting",
        "created_at": timestamp,
        "updated_at": timestamp,
        "texts": [],
        "images": [],
        "audio": [],
        "links": [],
    }


def _schedule_cleanup(user_id: str, session: dict) -> None:
    previous = _EXPIRY_TIMERS.pop(user_id, None)
    if previous is not None:
        previous.cancel()
    minutes = (
        COMPLETED_SESSION_RETENTION_MINUTES
        if session.get("status") == "completed"
        else SESSION_TTL_MINUTES
    )
    timer = threading.Timer(minutes * 60, cleanup_expired_sessions)
    timer.daemon = True
    _EXPIRY_TIMERS[user_id] = timer
    timer.start()


def _session_dir(session_id: str) -> Path:
    return SESSION_INPUT_ROOT / session_id


def _remove_session_files(session: dict | None) -> None:
    if not session:
        return
    session_id = str(session.get("session_id") or "")
    if not session_id:
        return
    root = SESSION_INPUT_ROOT.resolve()
    target = _session_dir(session_id).resolve()
    if target != root and root in target.parents:
        shutil.rmtree(target, ignore_errors=True)


def _is_expired(session: dict, now: datetime | None = None) -> bool:
    current = now or _now()
    age = current - _parse_timestamp(session["updated_at"])
    retention = (
        COMPLETED_SESSION_RETENTION_MINUTES
        if session.get("status") == "completed"
        else SESSION_TTL_MINUTES
    )
    return age >= timedelta(minutes=retention)


def create_or_get_session(user_id: str) -> dict:
    if not user_id:
        raise ValueError("user_id is required")
    cleanup_expired_sessions()
    with _LOCK:
        session = _STORE.get(user_id)
        if session is None or session.get("status") in {"completed", "expired"}:
            previous = session
            session = _new_session(user_id)
            _STORE.set(user_id, session)
            # Starting a new collection makes retained completed inputs obsolete.
            _remove_session_files(previous)
            _schedule_cleanup(user_id, session)
        return _copy(session)


def _collecting_session(user_id: str) -> dict:
    session = _STORE.get(user_id)
    if session is None or session.get("status") in {"completed", "expired"}:
        previous = session
        session = _new_session(user_id)
        _STORE.set(user_id, session)
        _remove_session_files(previous)
    if session.get("status") != "collecting":
        raise SessionStateError("Session is not accepting new input.")
    return session


def _append(user_id: str, field: str, value, limit: int, message: str) -> dict:
    cleanup_expired_sessions()
    with _LOCK:
        session = _collecting_session(user_id)
        if len(session[field]) >= limit:
            raise SessionLimitError(field, limit, message)
        session[field].append(value)
        session["updated_at"] = _iso()
        _STORE.set(user_id, session)
        _schedule_cleanup(user_id, session)
        return _copy(session)


def add_text_message(user_id: str, text: str) -> dict:
    text = str(text or "").strip()
    if not text:
        raise ValueError("text is required")
    return _append(
        user_id, "texts", text, MAX_TEXT_MESSAGES_PER_SESSION,
        "本次最多可輸入 3 則文字，請按『開始分析』或『清除重傳』。",
    )


def add_image_message(user_id: str, message_id: str, local_path: str) -> dict:
    return _append(
        user_id,
        "images",
        {"message_id": str(message_id), "local_path": str(local_path)},
        MAX_IMAGES_PER_SESSION,
        "本次最多可上傳 5 張圖片，請按『開始分析』或『清除重傳』。",
    )


def add_audio_message(user_id: str, message_id: str, local_path: str) -> dict:
    return _append(
        user_id,
        "audio",
        {"message_id": str(message_id), "local_path": str(local_path)},
        MAX_AUDIO_PER_SESSION,
        "本次最多可上傳 1 則語音，請按『開始分析』或『清除重傳』。",
    )


def add_link_message(user_id: str, link: str) -> dict:
    link = str(link or "").strip()
    if not link:
        raise ValueError("link is required")
    return _append(
        user_id, "links", link, MAX_LINKS_PER_SESSION,
        "本次最多可加入 3 個連結，請按『開始分析』或『清除重傳』。",
    )


def reserve_media_path(user_id: str, media_type: str, message_id: str) -> tuple[dict, Path]:
    """Atomically reserve a numbered path and session record before downloading."""
    if media_type not in {"image", "audio"}:
        raise ValueError(f"Unsupported media type: {media_type}")
    with _LOCK:
        session = create_or_get_session(user_id)
        field = "images" if media_type == "image" else "audio"
        index = len(session[field]) + 1
        extension = ".jpg" if media_type == "image" else ".m4a"
        path = _session_dir(session["session_id"]) / f"{media_type}_{index:03d}{extension}"
        if media_type == "image":
            updated = add_image_message(user_id, message_id, str(path))
        else:
            updated = add_audio_message(user_id, message_id, str(path))
        path.parent.mkdir(parents=True, exist_ok=True)
        return updated, path


def discard_media_message(user_id: str, media_type: str, message_id: str) -> None:
    field = "images" if media_type == "image" else "audio"
    with _LOCK:
        session = _STORE.get(user_id)
        if not session:
            return
        removed = [item for item in session[field] if item.get("message_id") == message_id]
        session[field] = [item for item in session[field] if item.get("message_id") != message_id]
        session["updated_at"] = _iso()
        for item in removed:
            Path(item.get("local_path", "")).unlink(missing_ok=True)


def get_session(user_id: str) -> dict | None:
    cleanup_expired_sessions()
    with _LOCK:
        return _copy(_STORE.get(user_id))


def clear_session(user_id: str) -> None:
    with _LOCK:
        session = _STORE.delete(user_id)
        timer = _EXPIRY_TIMERS.pop(user_id, None)
        if timer is not None:
            timer.cancel()
    _remove_session_files(session)


def mark_session_processing(user_id: str) -> dict:
    cleanup_expired_sessions()
    with _LOCK:
        session = _STORE.get(user_id)
        if session is None:
            raise SessionStateError("找不到可分析的工作階段。")
        if session.get("status") != "collecting":
            raise SessionStateError("工作階段已在處理中或已完成。")
        if not any(session.get(key) for key in ("texts", "images", "audio", "links")):
            raise SessionStateError("請先上傳圖片或輸入問題。")
        session["status"] = "processing"
        session["updated_at"] = _iso()
        _STORE.set(user_id, session)
        _schedule_cleanup(user_id, session)
        return _copy(session)


def complete_session(user_id: str) -> None:
    with _LOCK:
        session = _STORE.get(user_id)
        if session is None:
            return
        session["status"] = "completed"
        session["updated_at"] = _iso()
        _STORE.set(user_id, session)
        _schedule_cleanup(user_id, session)


def cleanup_expired_sessions(now: datetime | None = None) -> int:
    expired: list[dict] = []
    with _LOCK:
        for user_id, session in _STORE.items():
            if _is_expired(session, now):
                session["status"] = "expired"
                expired.append(session)
                _STORE.delete(user_id)
                timer = _EXPIRY_TIMERS.pop(user_id, None)
                if timer is not None and timer is not threading.current_thread():
                    timer.cancel()
    for session in expired:
        _remove_session_files(session)
    return len(expired)


def set_session_store(store: SessionStore) -> None:
    """Dependency injection hook for a future Redis/database implementation."""
    global _STORE
    with _LOCK:
        _STORE = store
