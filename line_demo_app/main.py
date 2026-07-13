import traceback

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from linebot.v3.webhook import InvalidSignatureError

try:
    from app_config import AUTO_ANALYZE_TEXT_ONLY, MULTI_MESSAGE_MODE_ENABLED
    from input_router import is_url
    from line_utils import create_webhook_handler, reply_text, reply_text_with_session_actions
    from session_manager import (
        SessionLimitError,
        SessionStateError,
        add_link_message,
        add_text_message,
        clear_session,
        get_session,
        mark_session_processing,
        reserve_media_path,
    )
    from webhook_tasks import (
        UNSUPPORTED_INPUT_MESSAGE,
        collect_media_in_background,
        process_event_in_background,
        process_session_in_background,
        reply_processing_message,
        session_processing_message,
    )
except ImportError:
    from .app_config import AUTO_ANALYZE_TEXT_ONLY, MULTI_MESSAGE_MODE_ENABLED
    from .input_router import is_url
    from .line_utils import create_webhook_handler, reply_text, reply_text_with_session_actions
    from .session_manager import (
        SessionLimitError,
        SessionStateError,
        add_link_message,
        add_text_message,
        clear_session,
        get_session,
        mark_session_processing,
        reserve_media_path,
    )
    from .webhook_tasks import (
        UNSUPPORTED_INPUT_MESSAGE,
        collect_media_in_background,
        process_event_in_background,
        process_session_in_background,
        reply_processing_message,
        session_processing_message,
    )

if __package__:
    # Keep the in-memory store canonical even when legacy test runners place
    # line_demo_app itself on sys.path and make standalone imports available.
    from .session_manager import (
        SessionLimitError,
        SessionStateError,
        add_link_message,
        add_text_message,
        clear_session,
        get_session,
        mark_session_processing,
        reserve_media_path,
    )


START_ANALYSIS_COMMANDS = {"開始分析", "分析", "完成上傳", "送出分析"}
CLEAR_SESSION_COMMANDS = {"清除", "重新上傳", "取消", "清除重傳"}
START_ANALYSIS_POSTBACK = "session_action=start_analysis"
CLEAR_SESSION_POSTBACK = "session_action=clear_session"

app = FastAPI()
parser = create_webhook_handler()


@app.get("/")
def health_check():
    return {"status": "ok", "app": "line_demo_app", "version": "v4-session"}


def _event_user_id(event) -> str:
    source = getattr(event, "source", None)
    return getattr(source, "user_id", "") or ""


def _build_background_payload(event) -> dict | None:
    message_type = getattr(event.message, "type", None)
    user_id = _event_user_id(event)
    if message_type == "text":
        return {"user_id": user_id, "input_type": "text", "text": event.message.text}
    if message_type in {"image", "audio", "voice"}:
        return {
            "user_id": user_id,
            "input_type": "audio" if message_type == "voice" else message_type,
            "message_id": getattr(event.message, "id", ""),
        }
    return None


def _normalize_command(text: str) -> str:
    return str(text or "").strip().replace("✅", "").replace("🗑️", "").strip()


def _is_start_command(text: str) -> bool:
    return _normalize_command(text) in START_ANALYSIS_COMMANDS


def _is_clear_command(text: str) -> bool:
    return _normalize_command(text) in CLEAR_SESSION_COMMANDS


def _reply_collected_text(reply_token: str, session: dict, text: str, link: bool = False) -> None:
    image_count = len(session.get("images") or [])
    if link:
        message = f"已記錄連結。目前共收到 {image_count} 張圖片。準備好後請按『開始分析』。"
    else:
        message = (
            f"已記錄問題：{text}\n"
            f"目前共收到 {image_count} 張圖片。準備好後請按『開始分析』。"
        )
    reply_text_with_session_actions(reply_token, message)


def _start_session(user_id: str, reply_token: str, background_tasks: BackgroundTasks) -> None:
    session = mark_session_processing(user_id)
    # The reply token is consumed exactly once here. Final cards use push_message.
    reply_text(reply_token, session_processing_message(session))
    background_tasks.add_task(process_session_in_background, session)


def _handle_multi_message_event(event, background_tasks: BackgroundTasks) -> None:
    event_type = getattr(event, "type", None)
    reply_token = getattr(event, "reply_token", None)
    user_id = _event_user_id(event)
    if not reply_token or not user_id:
        return

    if event_type == "postback":
        data = getattr(getattr(event, "postback", None), "data", "")
        if data == START_ANALYSIS_POSTBACK:
            _start_session(user_id, reply_token, background_tasks)
        elif data == CLEAR_SESSION_POSTBACK:
            clear_session(user_id)
            reply_text(reply_token, "已清除本次上傳內容，請重新上傳。")
        return

    if event_type != "message":
        return
    payload = _build_background_payload(event)
    if payload is None:
        reply_text(reply_token, UNSUPPORTED_INPUT_MESSAGE)
        return

    if payload["input_type"] in {"image", "audio"}:
        # Reserve the numbered slot synchronously so a rapid following start
        # action sees it; only the LINE content download is deferred.
        session, path = reserve_media_path(
            user_id, payload["input_type"], payload.get("message_id", "")
        )
        field = "images" if payload["input_type"] == "image" else "audio"
        payload["local_path"] = str(path)
        payload["media_count"] = len(session[field])
        background_tasks.add_task(collect_media_in_background, payload, reply_token)
        return

    text = payload.get("text", "")
    if _is_start_command(text):
        _start_session(user_id, reply_token, background_tasks)
        return
    if _is_clear_command(text):
        clear_session(user_id)
        reply_text(reply_token, "已清除本次上傳內容，請重新上傳。")
        return

    if is_url(text):
        session = add_link_message(user_id, text)
        _reply_collected_text(reply_token, session, text, link=True)
        return

    session_before = get_session(user_id)
    session = add_text_message(user_id, text)
    has_attachment = any(session.get(key) for key in ("images", "audio", "links"))
    is_first_text = not session_before or not session_before.get("texts")
    if AUTO_ANALYZE_TEXT_ONLY and is_first_text and not has_attachment:
        _start_session(user_id, reply_token, background_tasks)
    else:
        _reply_collected_text(reply_token, session, text)


def _handle_legacy_event(event, background_tasks: BackgroundTasks) -> None:
    if getattr(event, "type", None) != "message":
        return
    reply_token = getattr(event, "reply_token", None)
    if not reply_token:
        return
    payload = _build_background_payload(event)
    if payload is None:
        reply_text(reply_token, UNSUPPORTED_INPUT_MESSAGE)
        return
    reply_processing_message(reply_token)
    background_tasks.add_task(process_event_in_background, payload)


@app.post("/callback")
async def callback(request: Request, background_tasks: BackgroundTasks):
    signature = request.headers.get("X-Line-Signature", "")
    body_text = (await request.body()).decode("utf-8")
    try:
        events = parser.parse(body_text, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="Invalid signature")

    for event in events:
        try:
            if MULTI_MESSAGE_MODE_ENABLED:
                _handle_multi_message_event(event, background_tasks)
            else:
                _handle_legacy_event(event, background_tasks)
        except (SessionLimitError, SessionStateError, ValueError) as exc:
            reply_token = getattr(event, "reply_token", None)
            if reply_token:
                try:
                    reply_text(reply_token, str(exc))
                except Exception:
                    traceback.print_exc()
        except Exception as exc:
            # A session error must never make LINE retry the entire webhook batch.
            print("LINE session event failed:", exc)
            traceback.print_exc()

    return {"status": "ok"}
