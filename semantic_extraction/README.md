# Semantic Extraction Module

Semantic Extraction Module 是四個 tools 共用的下游模組，負責將文字內容轉成結構化語意資訊。

上游可以來自：

- 文字 tool
- 圖片 tool 的 OCR 文字
- 語音 tool 的轉錄文字
- 連結 tool 的網頁正文

## 它不是做什麼

- 不做資料庫查詢
- 不做知識圖譜比對
- 不判斷真偽
- 不做最終風險評分

## 執行流程

```text
文字 / 圖片 OCR / 語音轉錄 / 連結正文
↓
Semantic Extraction Module
↓
entities / claims / evidence_mentions / label_information
↓
資料庫、知識圖譜與可信度分析 Agent
```

## 安裝方式

```bash
pip install -r requirements.txt
```

## API Key

使用 `.env` 或環境變數 `OPENAI_API_KEY`：

```bash
OPENAI_API_KEY=your_api_key_here
```

## Structured Outputs

本模組使用 OpenAI Python SDK 的 Responses API：

```python
client.responses.parse(..., text_format=SemanticExtractionResult)
```

`extraction/schemas.py` 內的 Pydantic models 是 Structured Outputs 的 schema 來源。模型回傳會被解析為 `SemanticExtractionResult`，再由 `result_formatter.py` 轉成可寫出 JSON 的 dict。

預設模型是 `gpt-5.4-mini`。依 OpenAI 官方模型文件，`gpt-5.4-mini` 支援 Responses API 與 Structured Outputs，適合這類高頻、成本較敏感的結構化抽取工作。

## CLI 範例

```bash
python main.py --text "吃這個新研發的維生素V666可以多活10年"
python main.py --text "研究指出，某膠囊能根治糖尿病"
python main.py --text-file inputs/sample.txt
```

預設會將 JSON 寫入 `outputs/`，檔名格式為：

```text
<output_stem>_semantic_extraction.json
```

若未指定 `output_stem`，會自動使用時間戳。

## Python Service 使用方式

```python
from extraction.semantic_extraction_service import extract_semantic_information

result = extract_semantic_information(
    text="吃這個新研發的維生素V666可以多活10年",
    source_tool="text_tool",
    source_type="text",
)

print(result["extracted_information"]["claims"])
```

## Agent Tool 使用方式

```python
from tools.semantic_extraction_tool import extract_semantic_information_tool

result = extract_semantic_information_tool(
    text="研究指出，這款保健食品可以根治糖尿病",
    source_tool="text_tool",
    source_type="text",
)
```

後續最常使用的欄位包括：

- `extracted_information.entities`
- `extracted_information.claims`
- `extracted_information.evidence_mentions`
- `extracted_information.label_information`

## Service Function

```python
extract_semantic_information(
    text: str,
    source_tool: str = "unknown",
    source_type: str = "text",
    save_output: bool = True,
    output_stem: str | None = None,
) -> dict
```

輸入：

- `text`：要被抽取的原始文字
- `source_tool`：來源工具，例如 `text_tool`、`image_tool`、`speech_tool`、`link_tool`
- `source_type`：輸入類型，例如 `text`、`image_ocr_text`、`speech_transcript`、`webpage_text`
- `save_output`：是否寫出 JSON
- `output_stem`：輸出檔名前綴

輸出固定包含：

- `status`
- `source`
- `raw_content`
- `extracted_information.entities`
- `extracted_information.claims`
- `extracted_information.evidence_mentions`
- `extracted_information.label_information`
