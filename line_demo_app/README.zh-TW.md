# LINE Demo App

`line_demo_app` 是 Health Risk Analysis System 的 LINE Demo 層。它接收 LINE 訊息、將輸入送到 Research Pipeline、產生風險報告，並建立 LINE Flex Card。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 模組概覽

此 App 包含：

- FastAPI webhook 入口。
- text、image、audio、link 輸入路由。
- 呼叫 `research_pipeline` 的 Researcher Agent。
- 將 pipeline output 轉成報告的 Report Agent。
- LINE Flex Card templates。

## LINE Webhook 流程

```text
LINE message
  -> FastAPI callback
  -> 立即回覆：「🤖 多模態 Agent 正在分析，請稍候...」
  -> input_router
  -> researcher_agent
  -> research_pipeline
  -> report_agent
  -> templates
  -> 使用 push_message 推送最終 Flex Card
```

LINE webhook 會先回覆：

```text
🤖 多模態 Agent 正在分析，請稍候...
```

分析完成後，再使用 `push_message` 推送最終 Flex Card 報告。這樣可以避免同一個 `reply_token` 被使用兩次。

## 支援輸入

- `text`：一般文字；若偵測為 URL 則走 link 流程。
- `image`：儲存到 `inputs/` 後送入 image pipeline。
- `audio`：儲存到 `inputs/` 後送入 speech pipeline。
- `link`：送入 link pipeline，並可依設定啟用 embedded image analysis。

所有支援輸入都會先收到等待訊息。不支援的輸入會收到文字回覆：「目前僅支援文字、連結、圖片與語音輸入。」

## Researcher Agent

`researcher_agent.py` 載入 Research Pipeline service，並依輸入型態傳入正確參數。Knowledge Retrieval 與 Claim Detection 可透過設定預設啟用。

## Report Agent

`report_agent.py` 讀取 pipeline result，產生精簡報告，包括：

- 風險等級。
- 主要宣稱。
- 風險訊號。
- 可疑宣稱關鍵詞。
- 交互作用警示。
- Knowledge Retrieval 狀態與聲明。

報告不可把 `not_found` 解釋為安全。

## Flex Card Template

`templates.py` 將報告轉成 LINE Flex Card，可顯示：

- 整體風險等級。
- 主要宣稱。
- 風險訊號。
- 可疑宣稱關鍵詞。
- 交互作用警示。
- 安全建議。

## 環境變數

文件中只使用 placeholder：

```text
OPENAI_API_KEY=your_openai_api_key_here
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token_here
LINE_CHANNEL_SECRET=your_line_channel_secret_here
ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT=true
ENABLE_CLAIM_DETECTION_BY_DEFAULT=true
KNOWLEDGE_ADAPTER=local_csv
```

請勿提交 `.env` 或真實憑證。

## 本地測試

```powershell
cd line_demo_app
python local_test.py --text "這款產品可以根治糖尿病，保證有效。"
python local_test.py --text "https://example.com/article"
python local_test.py --image "../image_tool/inputs/test.jpg"
python local_test.py --audio "../speech_tool/inputs/test_claim.m4a"
```

本地測試會輸出：

- `outputs/latest_pipeline_result.json`
- `outputs/latest_report.json`
- `outputs/flex_preview.json`
- timestamped history files

## 執行 FastAPI

```powershell
cd line_demo_app
uvicorn main:app --reload --port 8000
```

健康檢查：

```powershell
curl http://127.0.0.1:8000/
```

## ngrok 設定

```powershell
ngrok http 8000
```

在 LINE Developers 設定 Webhook URL：

```text
https://your-ngrok-domain/callback
```

## 安全注意事項

- LINE 回覆只是初步篩選輔助，不是醫療建議。
- 等待訊息只代表分析已開始，不是分析結果。
- 高風險結果應由合格專業人員進一步確認。
- `not_found` 不代表安全。
- 查到產品資料不代表適合所有使用者。
- outputs 可能包含使用者內容，應妥善處理。
