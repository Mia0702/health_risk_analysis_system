# Health Risk Analysis System

Health Risk Analysis System 是一個用於學術展示與初步風險篩選的 Monorepo。系統可以處理文字、圖片、語音與網頁連結，萃取健康產品與宣稱相關資訊，並結合本地知識資料產生 LINE Demo 報告。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 專案概覽

本專案整合多個模組：

1. 將文字、圖片 OCR、語音轉文字或網頁內容整理成可分析文字。
2. 透過 Semantic Extraction 擷取產品、成分、宣稱、佐證與標示資訊。
3. 選擇性執行 Knowledge Retrieval，包括交互作用查詢、可疑宣稱關鍵詞偵測與合法保健食品查詢。
4. 產生 Demo 報告與 LINE Flex Card。

## 系統架構

```text
使用者輸入
  -> text_tool | image_tool | speech_tool | link_tool
  -> semantic_extraction
  -> research_pipeline
  -> optional knowledge_retrieval stages
  -> line_demo_app report and Flex Card
```

Knowledge Retrieval 預設使用 Local CSV。Neo4j 是選用功能，不應成為本地 Demo 的必要條件。

## 專案結構

```text
health_risk_analysis_system/
├── text_tool/
├── image_tool/
├── speech_tool/
├── link_tool/
├── semantic_extraction/
├── knowledge_retrieval/
├── research_pipeline/
├── line_demo_app/
├── docs/
├── scripts/
├── .env.example
├── requirements.txt
└── README.md
```

各模組產生的輸出通常位於各自的 `outputs/` 目錄，不應提交到 Git。

## 主要模組

- `text_tool`：處理直接輸入的文字。
- `image_tool`：使用 OpenAI Vision 或 OCR 流程分析圖片。
- `speech_tool`：將音訊轉成文字並清理內容。
- `link_tool`：擷取網頁文字並找出候選嵌入圖片。
- `semantic_extraction`：將內容轉成結構化健康宣稱資訊。
- `knowledge_retrieval`：提供交互作用、可疑宣稱關鍵詞、合法保健食品查詢。
- `research_pipeline`：整合工具、語意擷取與選用知識查詢階段。
- `line_demo_app`：提供 LINE Webhook、Report Agent 與 Flex Card。

## Knowledge Retrieval 功能

- 食品、保健品、藥物交互作用查詢。
- 可疑宣稱關鍵詞偵測，例如疾病療效、保證效果與誇大宣稱。
- 依 `health_food_produce.csv` 查詢合法保健食品資料。
- 判斷產品證況有效性。
- Local CSV Adapter 作為穩定預設。
- 選用 Neo4j Adapter 與資料匯入工具。

## 環境設定

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

macOS/Linux：

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

請在本機編輯 `.env`，不要提交 `.env`。

## 環境變數

文件中只使用 placeholder：

```text
OPENAI_API_KEY=your_openai_api_key_here
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token_here
LINE_CHANNEL_SECRET=your_line_channel_secret_here
NEO4J_URI=neo4j+s://your-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password_here
NEO4J_DATABASE=neo4j
```

`OPENAI_API_KEY` 用於 OpenAI 相關階段。LINE 變數只在 LINE Webhook App 需要。Neo4j 變數為選用。

## 執行範例

Research Pipeline：

```powershell
python research_pipeline/main.py --type text --text "這款產品可以根治糖尿病，保證有效。" --include-claim-detection
python research_pipeline/main.py --type image --image-path image_tool/inputs/test.jpg
python research_pipeline/main.py --type speech --audio-path speech_tool/inputs/test_claim.m4a
python research_pipeline/main.py --type link --url "https://example.com/article" --include-link-images
```

Knowledge Retrieval：

```powershell
cd knowledge_retrieval
python main.py --detect-claims --text "這款產品可以根治糖尿病，保證有效。"
python main.py --query-product --product-name "魚油"
python main.py --query-product --certificate-no "衛部健食字第A00235號"
```

## LINE Demo

本地測試：

```powershell
cd line_demo_app
python local_test.py --text "這款產品可以根治糖尿病，保證有效。"
```

啟動 Webhook App：

```powershell
cd line_demo_app
uvicorn main:app --reload --port 8000
```

使用 ngrok 對外公開後，在 LINE Developers 設定：

```text
https://your-ngrok-domain/callback
```

## Neo4j 選用設定

只有要使用圖資料庫匯入或查詢時才需要安裝：

```powershell
pip install neo4j
```

匯入資料：

```powershell
cd knowledge_retrieval
python main.py --import-to-neo4j
python main.py --import-food-drug-conflicts-to-neo4j
python main.py --import-health-food-products-to-neo4j
```

Neo4j 失敗不應阻擋 Local CSV 流程。

## 安全聲明

- 本專案不是醫療器材，也不提供醫療建議。
- `not_found` 只代表目前資料集沒有命中。
- 查到合法產品資料，不代表產品對所有人都安全或適合。
- 證況若為失效、註銷、廢止、撤銷或 unknown，必須謹慎解讀。
- Claim keyword detection 只是初步訊號，需要搭配上下文判斷。

## GitHub 與協作注意事項

- 不要提交 `.env`、API key、LINE token、Neo4j 密碼、outputs、cache 或虛擬環境。
- 資料來源變更應明確且可審查。
- 修改模組時優先補該模組附近的測試。
- `outputs/` 內報告屬於本地產物。

## 未來工作

- 將合法保健食品查詢作為 Research Pipeline 的選用階段。
- 強化多語言宣稱比對與上下文判斷。
- 擴充 Neo4j graph query 能力。
- 在報告中顯示產品許可證、核准宣稱、警語與交互作用風險。
