import os
from pathlib import Path

try:
    from .app_config import LINE_CHANNEL_ACCESS_TOKEN, LINE_CHANNEL_SECRET
except ImportError:
    from app_config import LINE_CHANNEL_ACCESS_TOKEN, LINE_CHANNEL_SECRET

from linebot.v3.webhook import WebhookParser
from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    MessagingApi,
    MessagingApiBlob,
    PushMessageRequest,
    ReplyMessageRequest,
    TextMessage,
    FlexMessage,
    FlexContainer,
    CameraAction,
    PostbackAction,
    QuickReply,
    QuickReplyItem,
)

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN or '')


def create_webhook_handler() -> WebhookParser:
    if not LINE_CHANNEL_SECRET:
        raise ValueError('LINE_CHANNEL_SECRET 未設定，請檢查 .env 配置。')
    return WebhookParser(LINE_CHANNEL_SECRET)


def create_line_bot_api() -> MessagingApi:
    api_client = ApiClient(configuration)
    return MessagingApi(api_client)


def reply_text(reply_token: str, text: str) -> None:
    with ApiClient(configuration) as api_client:
        line_api = MessagingApi(api_client)
        line_api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[TextMessage(text=text)],
            )
        )


def reply_flex(reply_token: str, alt_text: str, flex_content: dict) -> None:
    with ApiClient(configuration) as api_client:
        line_api = MessagingApi(api_client)
        line_api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[
                    FlexMessage(
                        altText=alt_text,
                        contents=FlexContainer.from_dict(flex_content),
                    )
                ],
            )
        )


def reply_text_with_session_actions(reply_token: str, text: str) -> None:
    """Reply once with the common session controls as LINE postbacks."""
    quick_reply = QuickReply(items=[
        QuickReplyItem(action=CameraAction(label="繼續上傳")),
        QuickReplyItem(action=PostbackAction(
            label="✅ 開始分析",
            data="session_action=start_analysis",
            displayText="開始分析",
        )),
        QuickReplyItem(action=PostbackAction(
            label="🗑️ 清除重傳",
            data="session_action=clear_session",
            displayText="清除重傳",
        )),
    ])
    with ApiClient(configuration) as api_client:
        MessagingApi(api_client).reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[TextMessage(text=text, quickReply=quick_reply)],
            )
        )


def push_text(user_id: str, text: str) -> None:
    with ApiClient(configuration) as api_client:
        line_api = MessagingApi(api_client)
        line_api.push_message(
            PushMessageRequest(
                to=user_id,
                messages=[TextMessage(text=text)],
            )
        )


def push_flex(user_id: str, alt_text: str, flex_content: dict) -> None:
    with ApiClient(configuration) as api_client:
        line_api = MessagingApi(api_client)
        line_api.push_message(
            PushMessageRequest(
                to=user_id,
                messages=[
                    FlexMessage(
                        altText=alt_text,
                        contents=FlexContainer.from_dict(flex_content),
                    )
                ],
            )
        )


def push_messages(user_id: str, messages: list[dict]) -> None:
    """Push several LINE Messaging API v3 message objects in one request."""
    converted = []
    for message in messages:
        if message.get("type") == "flex":
            converted.append(FlexMessage(
                altText=message.get("altText") or "Message",
                contents=FlexContainer.from_dict(message["contents"]),
            ))
        elif message.get("type") == "text":
            converted.append(TextMessage(text=message.get("text", "")))
        else:
            raise ValueError(f"Unsupported LINE message type: {message.get('type')}")
    with ApiClient(configuration) as api_client:
        MessagingApi(api_client).push_message(PushMessageRequest(to=user_id, messages=converted))


def download_line_message_content(message_id: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with ApiClient(configuration) as api_client:
        blob_api = MessagingApiBlob(api_client)
        content = blob_api.get_message_content(message_id)
        output_path.write_bytes(bytes(content))
    return output_path
