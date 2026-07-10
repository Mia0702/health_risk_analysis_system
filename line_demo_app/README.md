# LINE Demo App

`line_demo_app` is the LINE-facing demo layer for the Health Risk Analysis System. It receives LINE messages, routes input to the Research Pipeline, generates a risk report, and builds a LINE Flex Card.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Module Overview

The app contains:

- A FastAPI webhook entry point.
- Input routing for text, image, audio, and links.
- A researcher agent that calls `research_pipeline`.
- A report agent that turns pipeline output into a report.
- Flex Card templates for LINE replies.

## LINE Webhook Flow

```text
LINE message
  -> FastAPI callback
  -> immediate reply: "🤖 Multimodal Agent is analyzing, please wait..."
  -> input_router
  -> researcher_agent
  -> research_pipeline
  -> report_agent
  -> templates
  -> LINE push_message with final Flex Card
```

The LINE webhook now replies immediately with a processing message:

```text
🤖 Multimodal Agent is analyzing, please wait...
```

In the actual Traditional Chinese bot response, the message is:

```text
🤖 多模態 Agent 正在分析，請稍候...
```

The final Flex Card report is sent using `push_message` after the background analysis is complete. This avoids using the same `reply_token` twice.

## Supported Inputs

- `text`: analyzed as direct text unless it is detected as a URL.
- `image`: saved under `inputs/` and sent through the image pipeline.
- `audio`: saved under `inputs/` and sent through the speech pipeline.
- `link`: sent through the link pipeline, with embedded image analysis enabled by default where configured.

All supported inputs first receive the processing message. Unsupported inputs receive a short text reply explaining that only text, links, images, and audio are supported.

## Researcher Agent

`researcher_agent.py` loads the Research Pipeline service and passes the correct arguments for each input type. Knowledge Retrieval and Claim Detection can be enabled by default through app configuration.

## Report Agent

`report_agent.py` reads pipeline results and builds a compact report including:

- Risk level.
- Main claims.
- Risk signals.
- Claim keyword warnings.
- Interaction warnings.
- Knowledge retrieval status and disclaimers.

The report must not treat `not_found` as safe.

## Flex Card Template

`templates.py` converts the report into a LINE Flex Card. The card can show:

- Overall risk level.
- Main claims.
- Risk signals.
- Suspicious claim keywords.
- Interaction warnings.
- Safety suggestion.

## Environment Variables

Use placeholders only:

```text
OPENAI_API_KEY=your_openai_api_key_here
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token_here
LINE_CHANNEL_SECRET=your_line_channel_secret_here
ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT=true
ENABLE_CLAIM_DETECTION_BY_DEFAULT=true
KNOWLEDGE_ADAPTER=local_csv
```

Do not commit `.env` or real credentials.

## Local Test

```powershell
cd line_demo_app
python local_test.py --text "這款產品可以根治糖尿病，保證有效。"
python local_test.py --text "https://example.com/article"
python local_test.py --image "../image_tool/inputs/test.jpg"
python local_test.py --audio "../speech_tool/inputs/test_claim.m4a"
```

Local test outputs:

- `outputs/latest_pipeline_result.json`
- `outputs/latest_report.json`
- `outputs/flex_preview.json`
- timestamped history files

## Running FastAPI

```powershell
cd line_demo_app
uvicorn main:app --reload --port 8000
```

Health check:

```powershell
curl http://127.0.0.1:8000/
```

## ngrok Setup

```powershell
ngrok http 8000
```

Set the LINE Developers webhook URL to:

```text
https://your-ngrok-domain/callback
```

## Safety Notes

- The LINE reply is a screening aid, not medical advice.
- The processing reply only confirms that analysis has started; it is not a result.
- A high risk result should be reviewed by qualified professionals.
- `not_found` does not mean safe.
- Product records do not guarantee suitability for every user.
- Generated outputs may contain user content and should be handled carefully.
