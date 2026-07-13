import traceback
from datetime import datetime

try:
    from app_config import LINE_DEMO_INPUT_DIR
    from line_utils import (
        download_line_message_content,
        push_flex,
        push_text,
        reply_text,
    )
    from researcher_agent import (
        analyze_user_image,
        analyze_user_speech,
        analyze_user_text_or_link,
    )
    from report_agent import generate_demo_report
    from templates import build_flex_for_report, build_source_flex
    from multi_input_orchestrator import analyze_session
    from session_manager import (
        complete_session,
        discard_media_message,
        get_session,
        reserve_media_path,
    )
except ImportError:
    from .app_config import LINE_DEMO_INPUT_DIR
    from .line_utils import (
        download_line_message_content,
        push_flex,
        push_text,
        reply_text,
    )
    from .researcher_agent import (
        analyze_user_image,
        analyze_user_speech,
        analyze_user_text_or_link,
    )
    from .report_agent import generate_demo_report
    from .templates import build_flex_for_report, build_source_flex
    from .multi_input_orchestrator import analyze_session
    from .session_manager import (
        complete_session,
        discard_media_message,
        get_session,
        reserve_media_path,
    )

# Some legacy tests add line_demo_app itself to sys.path, which can make the
# standalone import branch succeed under a package import. Rebind stateful
# session dependencies to the canonical package module to avoid split stores.
if __package__:
    from .multi_input_orchestrator import analyze_session
    from .session_manager import complete_session, discard_media_message, get_session, reserve_media_path

try:
    from line_utils import push_messages
except ImportError:
    try:
        from .line_utils import push_messages
    except ImportError:  # compatibility for lightweight test doubles
        push_messages = None

try:
    from line_utils import reply_text_with_session_actions
except ImportError:
    try:
        from .line_utils import reply_text_with_session_actions
    except ImportError:  # compatibility for lightweight test doubles
        reply_text_with_session_actions = None

PROCESSING_MESSAGE = "🤖 多模態 Agent 正在分析，請稍候..."
UNSUPPORTED_INPUT_MESSAGE = "目前僅支援文字、連結、圖片與語音輸入。"
BACKGROUND_ERROR_MESSAGE = "分析過程發生問題，請稍後再試，或換一種輸入方式。"
FINAL_REPORT_ALT_TEXT = "Health Risk Analysis Report"


def _reply_session_status(reply_token: str, text: str) -> None:
    if reply_text_with_session_actions is not None:
        reply_text_with_session_actions(reply_token, text)
    else:
        reply_text(reply_token, text)


def _received_media_message(media_type: str, count: int) -> str:
    if media_type == "image":
        if count == 1:
            return "已收到第 1 張圖片。請繼續上傳產品正面、成分或許可證標示，也可以直接輸入想查詢的問題。"
        return f"已收到第 {count} 張圖片。目前共 {count} 張。"
    return "已收到語音。你可以繼續加入圖片或問題，準備好後請按『開始分析』。"


def collect_media_in_background(event_payload: dict, reply_token: str) -> None:
    """Download and store LINE media only; never starts the research pipeline."""
    user_id = event_payload.get("user_id", "")
    media_type = event_payload.get("input_type")
    message_id = event_payload.get("message_id", "")
    try:
        reserved_path = event_payload.get("local_path")
        if reserved_path:
            path = Path(reserved_path)
            count = int(event_payload.get("media_count") or 0)
        else:  # standalone/backward-compatible entry point
            session, path = reserve_media_path(user_id, media_type, message_id)
            field = "images" if media_type == "image" else "audio"
            count = len(session[field])
        download_line_message_content(message_id, path)
        current = get_session(user_id)
        field = "images" if media_type == "image" else "audio"
        if not current or not any(
            item.get("message_id") == message_id for item in current.get(field, [])
        ):
            path.unlink(missing_ok=True)
            return
        _reply_session_status(
            reply_token,
            _received_media_message(media_type, count),
        )
    except Exception as exc:
        discard_media_message(user_id, media_type, message_id)
        print("LINE session media collection failed:", exc)
        traceback.print_exc()
        try:
            reply_text(reply_token, str(exc) or BACKGROUND_ERROR_MESSAGE)
        except Exception:
            traceback.print_exc()


def session_processing_message(session: dict) -> str:
    image_count = len(session.get("images") or [])
    text_count = len(session.get("texts") or [])
    audio_count = len(session.get("audio") or [])
    link_count = len(session.get("links") or [])
    parts = [f"{image_count} 張圖片", f"{text_count} 則問題"]
    if audio_count:
        parts.append(f"{audio_count} 則語音")
    if link_count:
        parts.append(f"{link_count} 個連結")
    return f"🤖 已收到{'與'.join(parts)}，多模態 Agent 正在整合分析，請稍候……"


def process_session_in_background(session: dict) -> None:
    user_id = session.get("user_id", "")
    try:
        pipeline_result = analyze_session(session)
        report = generate_demo_report(pipeline_result)
        flex_content = build_flex_for_report(report)
        source_content = build_source_flex(
            report.get("evidence_sources", []), report.get("source_disclaimer", "")
        )
        push_final_report(user_id, flex_content, source_content)
        complete_session(user_id)
    except Exception as exc:
        print("LINE multi-input background analysis failed:", exc)
        traceback.print_exc()
        push_background_error(user_id)


def reply_processing_message(reply_token: str) -> None:
    reply_text(reply_token, PROCESSING_MESSAGE)


def push_final_report(user_id: str, flex_content: dict, source_content: dict | None = None) -> None:
    if not user_id:
        print("LINE push skipped: missing user_id.")
        return
    if source_content is None or push_messages is None:
        push_flex(user_id, FINAL_REPORT_ALT_TEXT, flex_content)
        return
    push_messages(user_id, [
        {"type": "flex", "altText": FINAL_REPORT_ALT_TEXT, "contents": flex_content},
        {"type": "flex", "altText": "官方資料來源", "contents": source_content},
    ])


def push_background_error(user_id: str) -> None:
    if not user_id:
        print("LINE error push skipped: missing user_id.")
        return
    push_text(user_id, BACKGROUND_ERROR_MESSAGE)


def build_pipeline_result(payload: dict) -> dict:
    input_type = payload.get("input_type")
    if input_type == "text":
        return analyze_user_text_or_link(payload.get("text", ""))
    if input_type == "image":
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        image_path = LINE_DEMO_INPUT_DIR / f"line_image_{timestamp}.jpg"
        saved_image_path = download_line_message_content(
            payload["message_id"],
            image_path,
        )
        return analyze_user_image(str(saved_image_path))
    if input_type == "audio":
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        audio_path = LINE_DEMO_INPUT_DIR / f"line_audio_{timestamp}.m4a"
        saved_audio_path = download_line_message_content(
            payload["message_id"],
            audio_path,
        )
        return analyze_user_speech(str(saved_audio_path))
    raise ValueError(f"Unsupported background input type: {input_type}")


def process_event_in_background(event_payload: dict) -> None:
    user_id = event_payload.get("user_id", "")
    if not user_id:
        print("Background analysis skipped final push: missing LINE user_id.")
        return

    try:
        pipeline_result = build_pipeline_result(event_payload)
        report = generate_demo_report(pipeline_result)
        flex_content = build_flex_for_report(report)
        source_content = build_source_flex(
            report.get("evidence_sources", []), report.get("source_disclaimer", "")
        )
        push_final_report(user_id, flex_content, source_content)
    except Exception as exc:
        print("LINE background analysis failed:", exc)
        traceback.print_exc()
        push_background_error(user_id)
