# Link Tool

Link Tool 會擷取網頁內容、抽取可讀文字，並辨識可供後續分析的嵌入圖片候選。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 職責

- 驗證並正規化 HTTP/HTTPS URL。
- 以 retry 與 timeout 機制擷取 HTML。
- 抽取可讀文章文字。
- 盡可能移除或標記低價值樣板內容。
- 找出 Research Pipeline link-image analysis 可用的嵌入圖片候選。
- 回傳結構化 JSON payload。

## 抽取策略

工具可依頁面結構與相依套件使用 JSON-LD article data、Trafilatura 與 BeautifulSoup fallback。

## 嵌入圖片

`embedded_images` 可能包含：

- `image_url`
- `alt_text`
- `title_text`
- `caption`
- `nearby_text`
- `location_hint`
- `is_candidate_for_analysis`
- `candidate_score`
- `candidate_reasons`

目前 CSS background images 不是主要處理目標。

## CLI

```powershell
python main.py --url "https://example.com/article"
```

## Python 使用

```python
from src.link_analysis_service import analyze_link

result = analyze_link("https://example.com/article")
print(result["content"]["text"])
print(result["embedded_images"])
```

## Agent Tool

```python
from tools.link_analysis_tool import analyze_link_tool

result = analyze_link_tool("https://example.com/article")
```

## 輸出

產生的文字與 JSON 檔位於 `outputs/`，不應提交。

## 限制

- JavaScript-heavy 網頁可能無法正確抽取。
- PDF 與不支援的 content type 會回傳 failed payload。
- 網頁抽取可能遺漏或包含雜訊文字。
