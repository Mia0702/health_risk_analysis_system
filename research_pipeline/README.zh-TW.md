# Research Pipeline

Research Pipeline 是整合層，會依輸入型態呼叫 text、image、speech 或 link 工具，接著執行 Semantic Extraction，並可選擇加入 claim detection、knowledge retrieval 與 link embedded image analysis。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 模組概覽

主要服務入口是 `run_research_pipeline()`。CLI 則包裝此服務，方便本地測試與 Demo。

## 支援輸入型態

- `text`：直接文字。
- `image`：本地圖片路徑。
- `speech`：本地音訊路徑。
- `link`：網頁 URL。

## Pipeline 流程

```text
input validation
  -> source tool
  -> analysis text extraction
  -> semantic extraction
  -> optional claim detection
  -> optional link embedded image stage
  -> optional knowledge retrieval
  -> pipeline JSON output
```

## Semantic Extraction Stage

Semantic Extraction 會接收整理後文字，回傳 entities、label information、claims、evidence mentions 與 possible red flags 等結構化資訊。

此階段可能需要 `OPENAI_API_KEY`。

## Claim Detection Stage

Claim Detection 會在 Semantic Extraction 後掃描原始分析文字中的可疑宣稱關鍵詞。輸出格式：

```json
{
  "enabled": true,
  "status": "found | not_found | failed",
  "result": {},
  "error": null
}
```

此階段失敗時不應中止整個 pipeline。

## Knowledge Retrieval Stage

Knowledge Retrieval 是選用階段，可在 Semantic Extraction 後查詢交互作用資料。預設使用 `local_csv`，也可選用 `neo4j`。

```powershell
python main.py --type text --text "product alpha with drug beta" --include-knowledge-retrieval
```

`not_found` 只代表目前資料集中沒有命中，不代表安全。

## Link Embedded Image Stage

link input 可使用 `--include-link-images` 啟用網頁嵌入圖片分析：

1. 從網頁擷取候選圖片。
2. 選出較可能有用的圖片。
3. 下載選定圖片。
4. 執行 image tool 與圖片 OCR 文字的 Semantic Extraction。
5. 合併網頁文字與圖片語意結果。

## CLI 用法

```powershell
python main.py --type text --text "這款產品可以根治糖尿病。" --include-claim-detection
python main.py --type image --image-path "../image_tool/inputs/test.jpg"
python main.py --type speech --audio-path "../speech_tool/inputs/test_claim.m4a"
python main.py --type link --url "https://example.com/article"
python main.py --type link --url "https://example.com/article" --include-link-images
python main.py --type text --text "product alpha with drug beta" --include-knowledge-retrieval --knowledge-adapter local_csv
```

## 輸出 JSON 結構

Pipeline output 包含：

```json
{
  "status": "success",
  "pipeline": {},
  "original_input": {},
  "tool_stage": {},
  "semantic_extraction_stage": {},
  "claim_detection_stage": {},
  "link_embedded_image_stage": {},
  "combined_semantic_result": {},
  "knowledge_retrieval_stage": {},
  "outputs": {}
}
```

失敗 payload 會包含 `error`，若可取得 claim detection 等可復原階段，也可能一併附上。

## 失敗與 fallback 行為

- 輸入驗證錯誤會回傳 `status: failed`。
- Tool 或 Semantic Extraction 失敗會回傳 failed payload。
- Claim Detection 與 Knowledge Retrieval 為選用階段，失敗時記錄於 stage，不應直接中止整個流程。
- Neo4j 失敗時，在支援處可 fallback 到 Local CSV。
- 查無資料不可描述為安全證明。
