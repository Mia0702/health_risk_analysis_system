# Image Tool

Image Tool 會分析圖片輸入，擷取文字或視覺宣稱資訊，供後續 Semantic Extraction 使用。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 職責

- 載入本地圖片檔。
- 驗證圖片路徑與支援格式。
- 依設定執行圖片分析。
- 以結構化 payload 回傳 OCR 或 Vision 文字。
- 可選擇儲存 JSON 與文字輸出。

## 分析引擎

專案可依設定與相依套件使用 OpenAI Vision 或 OCR 相關流程。OpenAI 相關分析需要 `OPENAI_API_KEY`。

## CLI

```powershell
python main.py inputs/test.jpg --engine openai_vision
python main.py inputs/test.jpg --engine easyocr --auto-select
```

## Python 使用

```python
from src.image_analysis_service import analyze_image

payload = analyze_image("inputs/test.jpg", engine="openai_vision")
print(payload["ocr_result"]["text"])
```

## Agent Tool

```python
from tools.image_analysis_tool import analyze_product_image_tool

payload = analyze_product_image_tool("inputs/test.jpg")
```

## 輸出

產生的輸出位於 `outputs/`。預處理圖片、評估報告與分析 JSON 不應提交。

## 注意事項

圖片 OCR 可能不完整。重要情境下應回看原始圖片並人工確認。
