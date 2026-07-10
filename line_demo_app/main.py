import traceback

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from linebot.v3.webhook import InvalidSignatureError

try:
    from line_utils import create_webhook_handler, reply_text
    from webhook_tasks import (
        UNSUPPORTED_INPUT_MESSAGE,
        process_event_in_background,
        reply_processing_message,
    )
except ImportError:
    from .line_utils import create_webhook_handler, reply_text
    from .webhook_tasks import (
        UNSUPPORTED_INPUT_MESSAGE,
        process_event_in_background,
        reply_processing_message,
    )

app = FastAPI()
parser = create_webhook_handler()


@app.get("/")
def health_check():
    return {"status": "ok", "app": "line_demo_app", "version": "v3"}


def _event_user_id(event) -> str:
    source = getattr(event, "source", None)
    return getattr(source, "user_id", "") or ""


def _build_background_payload(event) -> dict | None:
    message_type = getattr(event.message, "type", None)
    user_id = _event_user_id(event)

    if message_type == "text":
        return {
            "user_id": user_id,
            "input_type": "text",
            "text": event.message.text,
        }
    if message_type in {"image", "audio", "voice"}:
        return {
            "user_id": user_id,
            "input_type": "audio" if message_type == "voice" else message_type,
            "message_id": getattr(event.message, "id", ""),
        }
    return None


@app.post("/callback")
async def callback(request: Request, background_tasks: BackgroundTasks):
    signature = request.headers.get("X-Line-Signature", "")
    body = await request.body()
    body_text = body.decode("utf-8")

    try:
        events = parser.parse(body_text, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="Invalid signature")

    for event in events:
        if getattr(event, "type", None) != "message":
            continue

        reply_token = getattr(event, "reply_token", None)
        if not reply_token:
            continue

        payload = _build_background_payload(event)
        if payload is None:
            reply_text(reply_token, UNSUPPORTED_INPUT_MESSAGE)
            continue

        try:
            reply_processing_message(reply_token)
        except Exception as exc:
            print("LINE processing message reply failed:", exc)
            traceback.print_exc()
            continue

        background_tasks.add_task(process_event_in_background, payload)

    return {"status": "ok"}
