# Text Tool

## 模組定位

Text Tool 負責將使用者直接輸入的純文字轉成標準化可傳遞資料。

## 它不做什麼

- 不做 semantic extraction
- 不判斷真假
- 不做資料庫查詢
- 不做知識圖譜
- 不做風險分析

## 流程

User Text
↓
Text Tool
↓
Cleaned Text txt / json
↓
後續可交給 semantic_extraction

## CLI 用法

```bash`
python main.py --text "吃這款新研發的維生素 V666 可以多活十年。"
```

## Python Service 用法

```python
from src.text_analysis_service import analyze_text

result = analyze_text(
    "研究指出，這款保健食品可以根治糖尿病。"
)

print(result["content"]["text"])
```

## Agent Tool 用法

```python
from tools.text_analysis_tool import analyze_text_tool

result = analyze_text_tool(
    "吃這款新研發的維生素 V666 可以多活十年。"
)

print(result["content"]["text"])
```

## 後續與 semantic_extraction 串接

Text Tool 輸出的：

```python
result["content"]["text"]
```

可直接傳入 semantic_extraction 模組。

## 輸出檔案

預設輸出到 `outputs/`：

- `outputs/<stem>_text_result.txt`
- `outputs/<stem>_text_result.json`

目前 `.gitignore` 會忽略 `outputs/*.txt` 與 `outputs/*.json`，避免測試輸出檔被提交。
