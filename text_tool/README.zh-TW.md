# Text Tool

Text Tool 會驗證並整理使用者直接輸入的文字，供 Semantic Extraction 與 Research Pipeline 使用。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 職責

- 接收直接文字輸入。
- 驗證內容不可為空。
- 進行輕量文字清理。
- 回傳含 `content.text` 的 JSON payload。
- 可選擇輸出文字與 JSON 檔案。

## CLI

```powershell
python main.py --text "這款產品可以根治糖尿病。"
```

## Python 使用

```python
from src.text_analysis_service import analyze_text

result = analyze_text("這款產品可以根治糖尿病。")
print(result["content"]["text"])
```

## Agent Tool

```python
from tools.text_analysis_tool import analyze_text_tool

result = analyze_text_tool("這款產品可以根治糖尿病。")
```

## 輸出

啟用儲存時，產生檔案會寫入 `outputs/`。請勿提交 generated outputs。
