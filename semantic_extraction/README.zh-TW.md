# Semantic Extraction

Semantic Extraction 會將各工具整理後的文字轉成結構化健康宣稱資訊。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 職責

- 接收 text、image、speech、link 工具產生的文字。
- 擷取 entities、claims、evidence mentions、label information。
- 回傳符合 schema 的 JSON payload。
- 可選擇儲存 semantic extraction output。

## 環境變數

OpenAI 相關語意擷取需要：

```text
OPENAI_API_KEY=your_openai_api_key_here
```

## Structured Output

此模組使用 `extraction/schemas.py` 中的 Pydantic schema 定義輸出結構。

主要欄位：

- `extracted_information.entities`
- `extracted_information.claims`
- `extracted_information.evidence_mentions`
- `extracted_information.label_information`

## CLI

```powershell
python main.py --text "這款產品可以根治糖尿病。"
python main.py --text-file inputs/sample.txt
```

## Python 使用

```python
from extraction.semantic_extraction_service import extract_semantic_information

result = extract_semantic_information(
    text="這款產品可以根治糖尿病。",
    source_tool="text_tool",
    source_type="text",
)
```

## Agent Tool

```python
from tools.semantic_extraction_tool import extract_semantic_information_tool

result = extract_semantic_information_tool(
    text="這款產品可以根治糖尿病。",
    source_tool="text_tool",
    source_type="text",
)
```

## 輸出

啟用儲存時，JSON 檔會寫入 `outputs/`。

## 安全注意事項

Semantic Extraction 可能遺漏上下文或過度擷取宣稱。下游階段應把結果視為初步結構化表示，而不是最終判斷。
