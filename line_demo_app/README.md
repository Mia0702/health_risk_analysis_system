# line_demo_app

LINE demo app，負責接收 LINE 文字、連結、圖片與語音輸入，呼叫 `research_pipeline`，並回傳風險摘要 Flex Card。

## LINE Demo v3

支援：

- 文字
- 連結
- 圖片
- 語音

目前流程：

- 文字與連結會由 `researcher_agent.analyze_user_text_or_link()` 判斷後送進 text / link pipeline。
- 圖片會先下載到 `line_demo_app/inputs/line_image_YYYYMMDD_HHMMSS.jpg`，再送進 image pipeline。
- 語音會先下載到 `line_demo_app/inputs/line_audio_YYYYMMDD_HHMMSS.m4a`，再送進 speech pipeline。
- pipeline result 會交給 `report_agent.generate_demo_report()` 與 `templates.build_risk_report_flex()` 產生 LINE Flex Card。

## 本地測試

```bash
cd line_demo_app
python local_test.py --text "吃這款新研發的維生素 V666 可以多活十年。"
python local_test.py --text "https://www.ckd-tsn.org.tw/news-view.php?ID=87"
python local_test.py --image "../image_tool/inputs/test.jpg"
python local_test.py --audio "../speech_tool/inputs/test_claim.m4a"
```

`local_test.py` 會輸出：

- `outputs/latest_pipeline_result.json`
- `outputs/latest_report.json`
- `outputs/flex_preview.json`
- `outputs/YYYYMMDD_HHMMSS_<input_type>_*` 歷史紀錄檔

## 啟動方式

```bash
cd line_demo_app
uvicorn main:app --reload --port 8000
```

健康檢查：

```bash
curl http://127.0.0.1:8000/
```

## ngrok 測試

```bash
ngrok http 8000
```

LINE Developers Webhook URL 設定：

```text
https://你的-ngrok網址/callback
```

## 測試流程

1. 傳文字，例如「吃這款新研發的維生素 V666 可以多活十年。」
2. 傳網址，例如 `https://www.ckd-tsn.org.tw/news-view.php?ID=87`
3. 傳產品圖片或含有健康宣稱文字的圖片
4. 傳語音，內容可念出健康宣稱

## 環境變數

請建立 `line_demo_app/.env` 或專案根目錄 `.env`：

```env
OPENAI_API_KEY=your_openai_api_key_here
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token_here
LINE_CHANNEL_SECRET=your_line_channel_secret_here
```

`app_config.py` 會載入：

- `line_demo_app/.env`
- 專案根目錄 `.env`

## 注意事項

- 本 demo 尚未接資料庫與知識圖譜。
- 目前為初步風險分析。
- 結果不能取代醫師或專業判斷。
## Knowledge Retrieval

LINE demo enables Knowledge Retrieval by default:

```python
ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT = True
```

`researcher_agent.py` passes `include_knowledge_retrieval=True` for text, link, image, and speech flows when the config is enabled.

`report_agent.py` reads `pipeline_result["knowledge_retrieval_stage"]` and adds:

- `interaction_warnings`
- `knowledge_status`
- `knowledge_disclaimer`

Interaction severity can raise the final report risk level using this order: `high > medium > low > unknown`. Flex cards show at most 3 interaction warnings. `not_found` and `failed` statuses are shown as caution messages and must not be presented as safety confirmation.
