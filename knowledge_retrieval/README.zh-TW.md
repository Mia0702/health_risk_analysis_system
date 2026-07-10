# Knowledge Retrieval

Knowledge Retrieval 是 Health Risk Analysis System 的本地知識查詢層，支援交互作用查詢、可疑宣稱關鍵詞偵測，以及合法保健食品產品查詢。預設使用 Local CSV，Neo4j 為選用功能。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 模組概覽

本模組可透過 `main.py` 直接使用，也可由 `research_pipeline` 或 agent tool 呼叫。不同知識任務保持分離：

- 成分、食品、保健品與藥物交互作用查詢。
- 可疑宣稱關鍵詞偵測。
- 合法保健食品資料與證況查詢。

## 資料檔案

- `data/food_drug_conflicts.csv`：食品或成分禁忌資料。
- `data/health_triples_normalized.csv`：正規化交互作用 triples。
- `data/health_triples_with_reasons.csv`：含原因與症狀的來源 triples。
- `data/claim_keywords.csv`：可疑宣稱關鍵詞；loader 支援 `utf-8-sig`、`utf-8`、`cp950`、`big5`。
- `data/claim_keywords_utf8.csv`：選用的 UTF-8-SIG 轉檔版本。
- `data/health_food_produce.csv`：合法保健食品產品資料。

## 交互作用查詢

交互作用查詢可檢查產品、成分與食品、藥物、保健品之間是否可能有衝突。

```powershell
python main.py --subject "fish oil" --object "warfarin"
python main.py --semantic-json "../semantic_extraction/outputs/example.json"
```

結果會包含查詢條件、interaction results、warnings、adapter metadata，以及 Neo4j 不可用時的 fallback 資訊。

## 可疑宣稱關鍵詞偵測

Claim Detection 會掃描疾病療效、疾病預防、保證效果、誇大用語與權威背書等可疑關鍵詞。

```powershell
python main.py --detect-claims --text "這款產品可以根治糖尿病，保證有效。"
```

結果包含 `claim_keyword_status`、命中關鍵詞、風險等級、權重、類別、原因與 warnings。`not_found` 不代表安全。

## 保健食品產品查詢

產品查詢讀取 `health_food_produce.csv`，支援：

- 產品名稱查詢。
- 許可證字號查詢。
- 申請商查詢。
- 顯示核准功效與核准宣稱。
- 在 JSON 中提供警語與注意事項。

```powershell
python main.py --query-product --product-name "魚油"
python main.py --query-product --certificate-no "衛部健食字第A00235號"
python main.py --query-product --company-name "大研生醫"
```

## 證況與有效性

每筆產品查詢結果都包含：

```json
{
  "certificate_validity": "valid | expired | revoked | unknown",
  "certificate_status_warning": "..."
}
```

判斷規則：

- `valid`：證況包含 `核可`，且不含失效、註銷、廢止或撤銷。
- `expired`：證況包含 `本證失效`、`失效` 或 `逾期`。
- `revoked`：證況包含 `註銷`、`廢止` 或 `撤銷`。
- `unknown`：空白或無法辨識。

查詢結果排序為 `valid`、`unknown`、`expired`、`revoked`。

## Local CSV Adapter

Local CSV Adapter 是預設且穩定的查詢來源，不需要外部服務，適合測試、Demo 與離線使用。

## 選用 Neo4j Adapter

只有在使用 graph import 或 graph query 時需要設定：

```text
NEO4J_URI=neo4j+s://your-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password_here
NEO4J_DATABASE=neo4j
```

請勿提交真實憑證。

## 匯入 Neo4j

```powershell
python main.py --import-to-neo4j
python main.py --import-food-drug-conflicts-to-neo4j
python main.py --import-health-food-products-to-neo4j
```

清空後重新匯入：

```powershell
python main.py --import-health-food-products-to-neo4j --clear-existing
```

若 Neo4j constraint 不支援，importer 會記錄 warning，並在可行時繼續匯入。

## CLI 範例

```powershell
python main.py --detect-claims --text "這款產品可以根治糖尿病，保證有效。"
python main.py --query-product --product-name "魚油"
python main.py --query-product --product-name "魚油" --adapter local_csv
python main.py --query-product --product-name "魚油" --adapter neo4j
python main.py --convert-claim-keywords-to-utf8
```

## 輸出格式

產品查詢輸出：

```json
{
  "status": "success",
  "product_query_status": "found",
  "query": {},
  "products": [
    {
      "certificate_no": "...",
      "product_name": "...",
      "company_name": "...",
      "certificate_status": "核可",
      "certificate_validity": "valid",
      "certificate_status_warning": "..."
    }
  ],
  "summary": {
    "total_found": 1,
    "valid_count": 1,
    "expired_count": 0,
    "revoked_count": 0,
    "unknown_count": 0
  },
  "warnings": []
}
```

## 警語與安全注意事項

- `not_found` 不代表安全、合法或無風險。
- 查到產品資料不代表該產品適合所有使用者。
- 證況為失效、註銷、廢止、撤銷或 unknown，不應視為目前有效核可。
- 交互作用與關鍵詞偵測都只是初步篩選訊號。
