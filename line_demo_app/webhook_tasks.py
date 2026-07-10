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
    from templates import build_risk_report_flex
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
    from .templates import build_risk_report_flex

PROCESSING_MESSAGE = "🤖 多模態 Agent 正在分析，請稍候..."
UNSUPPORTED_INPUT_MESSAGE = "目前僅支援文字、連結、圖片與語音輸入。"
BACKGROUND_ERROR_MESSAGE = "分析過程發生問題，請稍後再試，或換一種輸入方式。"
FINAL_REPORT_ALT_TEXT = "Health Risk Analysis Report"


def reply_processing_message(reply_token: str) -> None:
    reply_text(reply_token, PROCESSING_MESSAGE)


def push_final_report(user_id: str, flex_content: dict) -> None:
    if not user_id:
        print("LINE push skipped: missing user_id.")
        return
    push_flex(user_id, FINAL_REPORT_ALT_TEXT, flex_content)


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
        flex_content = build_risk_report_flex(report)
        push_final_report(user_id, flex_content)
    except Exception as exc:
        print("LINE background analysis failed:", exc)
        traceback.print_exc()
        push_background_error(user_id)
