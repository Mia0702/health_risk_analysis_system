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
    MessageAction,
    QuickReply,
    QuickReplyItem,
)

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN or '')
IMAGE_COLLECTION_ACK_TEXT = "圖片收到，正在確認內容…"


def _image_controls() -> QuickReply:
    return QuickReply(
        items=[
            QuickReplyItem(action=MessageAction(label="開始分析", text="開始分析")),
            QuickReplyItem(action=MessageAction(label="取消本次查詢", text="取消本次查詢")),
        ]
    )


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
                messages=[TextMessage(
                    text=text,
                    quickReply=_image_controls() if text == IMAGE_COLLECTION_ACK_TEXT else None,
                )],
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
                        quickReply=_image_controls() if alt_text == "已收到圖片" else None,
                    )
                ],
            )
        )


def push_text(user_id: str, text: str) -> None:
    """在背景分析完成後，主動推播文字訊息給使用者（reply_token 已在等待訊息時用掉，須改用 push）。"""
    with ApiClient(configuration) as api_client:
        line_api = MessagingApi(api_client)
        line_api.push_message(
            PushMessageRequest(
                to=user_id,
                messages=[TextMessage(text=text)],
            )
        )


def push_flex(user_id: str, alt_text: str, flex_content: dict) -> None:
    """在背景分析完成後，主動推播 Flex 分析結果卡片給使用者。"""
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


def download_line_message_content(message_id: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with ApiClient(configuration) as api_client:
        blob_api = MessagingApiBlob(api_client)
        content = blob_api.get_message_content(message_id)
        output_path.write_bytes(bytes(content))
    return output_path
