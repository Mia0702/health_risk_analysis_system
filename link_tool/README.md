# Link Tool

Link Tool 負責將網址轉成可分析的文字內容與網頁內候選圖片清單。它的定位是「連結輸入、正文擷取、候選圖片發現」，不是風險判斷模組。

## 模組定位

URL
↓
Link Tool
↓
標題 + 正文 + embedded_images
↓
txt / json
↓
後續可交給 semantic_extraction 或 image_tool

## 它不做什麼

- 不判斷真假
- 不做風險分析
- 不查資料庫
- 不做知識圖譜
- 不做 semantic extraction
- 不使用 OpenAI API
- 不分析圖片內容
- 不下載圖片檔案

## 支援範圍

支援：

- 一般公開可讀的 HTTP / HTTPS 網頁
- HTML 頁面
- 一般文章頁、商品介紹頁、保健食品販售頁、新聞文章、部落格文章
- CLI 測試
- Python service function
- Agent-friendly tool wrapper

暫不支援：

- 需要登入的頁面
- 需要付費牆的頁面
- 極度依賴 JavaScript 才能顯示內容的網站
- PDF 連結
- 影片頁面逐字稿
- CSS background-image
- 社群平台複雜內嵌內容
- 爬蟲大量分頁

## 穩定性強化策略

Link Tool 會清理常見追蹤參數，例如 `utm_*`、`fbclid`、`gclid`、`guccounter`、`guce_referrer`。URL 清理不會刪除所有 query string，會保留一般必要參數，例如 `?id=123`。

請求使用 `requests.Session` 搭配 retry 機制。timeout 分為 connect timeout 與 read timeout：

- connect timeout：5 秒
- read timeout：30 秒

對暫時性 HTTP 錯誤會自動重試：`429`、`500`、`502`、`503`、`504`。

## 正文擷取精準度策略

Link Tool 會依序嘗試：

1. JSON-LD 中的 `Article` / `NewsArticle` / `BlogPosting` `articleBody`
2. Trafilatura precision mode
3. BeautifulSoup fallback

新聞頁常見的頁尾雜訊會做保守裁切，例如「更多新聞」、「延伸閱讀」、「相關新聞」、「其他人也在看」。裁切只會在這些標題出現在文本後 45% 之後時觸發，避免誤裁正文。裁切資訊會記錄在 JSON 的 `cleanup_metadata`。

## 網頁內候選圖片擷取

Link Tool 會額外找出頁面中的圖片資訊，輸出在 `embedded_images`。這一層只做圖片發現與候選評分，不會自行分析圖片內容。未來可將 `is_candidate_for_analysis = true` 的圖片交給 image_tool 做視覺分析。

`embedded_images` 會包含：

- `image_url`
- `alt_text`
- `title_text`
- `caption`
- `nearby_text`
- `location_hint`
- `width`
- `height`
- `is_candidate_for_analysis`
- `candidate_score`
- `candidate_reasons`

這樣做是為了避免漏掉以圖片承載的詐騙宣稱、誇大廣告、成分表、產品圖與關鍵證據。

目前支援：

- `<img src="...">`
- `<img data-src="...">`
- `<img data-lazy-src="...">`
- `<img data-original="...">`
- `<img srcset="...">`
- `<picture>` / `<source srcset="...">`

不支援 CSS `background-image`。

## 安裝方式

```bash
pip install -r requirements.txt
```

## CLI 用法

```bash
python main.py --url "https://example.com/article"
```

成功時會輸出：

- `outputs/<stem>_result.txt`
- `outputs/<stem>_result.json`

## Python service 用法

```python
from src.link_analysis_service import analyze_link

result = analyze_link("https://example.com/article")
print(result["content"]["text"])
print(result["embedded_images"])
```

輸入錯誤會 raise `ValueError`。抓取或解析失敗會回傳 failed payload。

## Agent Tool 用法

```python
from tools.link_analysis_tool import analyze_link_tool

result = analyze_link_tool("https://example.com/article")
print(result["content"]["text"])
```

後續 semantic_extraction 模組最常使用：

```python
result["content"]["text"]
```

後續 image_tool 可使用：

```python
[
    image
    for image in result["embedded_images"]
    if image["is_candidate_for_analysis"]
]
```

## 輸出 JSON 格式

```json
{
  "status": "success",
  "source": {
    "tool": "link_tool",
    "type": "webpage"
  },
  "input": {
    "original_url": "https://example.com/page?utm_source=test&id=123",
    "normalized_url": "https://example.com/page?id=123"
  },
  "request_metadata": {
    "removed_query_params": ["utm_source"],
    "http_status_code": 200,
    "content_type": "text/html; charset=utf-8"
  },
  "cleanup_metadata": {
    "boilerplate_removed": false,
    "removed_sections": []
  },
  "content": {
    "final_url": "https://example.com/page?id=123",
    "title": "頁面標題",
    "text": "擷取出的主要正文",
    "extraction_method": "json_ld_article_body"
  },
  "embedded_images": [
    {
      "image_url": "https://example.com/images/banner.jpg",
      "alt_text": "吃這個維生素可以多活10年",
      "title_text": null,
      "caption": null,
      "nearby_text": "專家推薦，最新突破...",
      "location_hint": "article_body",
      "width": 800,
      "height": 450,
      "is_candidate_for_analysis": true,
      "candidate_score": 0.77,
      "candidate_reasons": [
        "inside_article_body",
        "large_image",
        "alt_text_contains_claim_keyword"
      ]
    }
  ],
  "outputs": {
    "result_text_file": "outputs/example_result.txt",
    "result_json_file": "outputs/example_result.json"
  }
}
```

失敗時：

```json
{
  "status": "failed",
  "source": {
    "tool": "link_tool",
    "type": "webpage"
  },
  "input": {
    "original_url": "https://example.com/file.pdf",
    "normalized_url": "https://example.com/file.pdf"
  },
  "error": {
    "type": "unsupported_content_type",
    "message": "Unsupported content type: application/pdf"
  }
}
```

## 測試建議

可先測：

- Yahoo 新聞等帶有 `guccounter`、`guce_referrer` 的網址
- 含產品圖、banner、成分表的保健食品販售頁
- 商品介紹頁
- 含圖表或資訊圖的新聞文章
- 有 lazy-loading 圖片的部落格文章
- 404 頁面或非 HTML 連結，確認 failed payload

執行本地單元測試：

```bash
python -m unittest discover tests
```
