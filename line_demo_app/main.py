import traceback
from datetime import datetime

from fastapi import FastAPI, Request, HTTPException
from linebot.v3.webhook import InvalidSignatureError

try:
    from app_config import LINE_DEMO_INPUT_DIR
    from line_utils import (
        create_webhook_handler,
        download_line_message_content,
        reply_text,
        reply_flex,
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
        create_webhook_handler,
        download_line_message_content,
        reply_text,
        reply_flex,
    )
    from .researcher_agent import (
        analyze_user_image,
        analyze_user_speech,
        analyze_user_text_or_link,
    )
    from .report_agent import generate_demo_report
    from .templates import build_risk_report_flex

app = FastAPI()
parser = create_webhook_handler()

ERROR_REPLY_TEXT = '分析時發生問題，請稍後再試。若是圖片或語音，請確認內容清楚後重新傳送。'


@app.get('/')
def health_check():
    return {'status': 'ok', 'app': 'line_demo_app', 'version': 'v3'}


def _reply_pipeline_report(reply_token: str, pipeline_result: dict) -> None:
    report = generate_demo_report(pipeline_result)
    flex_content = build_risk_report_flex(report)
    reply_flex(reply_token, '保健食品風險分析', flex_content)


@app.post('/callback')
async def callback(request: Request):
    signature = request.headers.get('X-Line-Signature', '')
    body = await request.body()
    body_text = body.decode('utf-8')

    try:
        events = parser.parse(body_text, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail='Invalid signature')

    for event in events:
        if getattr(event, 'type', None) != 'message':
            continue

        reply_token = getattr(event, 'reply_token', None)
        if not reply_token:
            continue

        message_type = getattr(event.message, 'type', None)

        if message_type == 'text':
            user_text = event.message.text
            try:
                pipeline_result = analyze_user_text_or_link(user_text)
                _reply_pipeline_report(reply_token, pipeline_result)
            except Exception as exc:
                print('文字分析時發生錯誤：', exc)
                traceback.print_exc()
                reply_text(reply_token, ERROR_REPLY_TEXT)
        elif message_type == 'image':
            try:
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                image_path = LINE_DEMO_INPUT_DIR / f'line_image_{timestamp}.jpg'
                message_id = getattr(event.message, 'id')
                saved_image_path = download_line_message_content(message_id, image_path)

                pipeline_result = analyze_user_image(str(saved_image_path))
                _reply_pipeline_report(reply_token, pipeline_result)
            except Exception as exc:
                print('圖片分析時發生錯誤：', exc)
                traceback.print_exc()
                reply_text(reply_token, ERROR_REPLY_TEXT)
        elif message_type == 'audio':
            try:
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                audio_path = LINE_DEMO_INPUT_DIR / f'line_audio_{timestamp}.m4a'
                message_id = getattr(event.message, 'id')
                saved_audio_path = download_line_message_content(message_id, audio_path)

                pipeline_result = analyze_user_speech(str(saved_audio_path))
                _reply_pipeline_report(reply_token, pipeline_result)
            except Exception as exc:
                print('語音分析時發生錯誤：', exc)
                traceback.print_exc()
                reply_text(reply_token, ERROR_REPLY_TEXT)
        else:
            reply_text(
                reply_token,
                '目前 demo v3 支援文字、網址、圖片與語音輸入。',
            )

    return {'status': 'ok'}
