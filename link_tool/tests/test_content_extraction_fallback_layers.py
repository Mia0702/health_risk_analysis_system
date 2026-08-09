"""P0 迴歸測試：一般電商／品牌產品頁的多層 extraction fallback。

核心原則：HTTP 抓取成功但 Trafilatura／DOM 主正文萃取拿不到足夠文字時，
不得直接判定整個網址分析失敗；只要 JSON-LD／OpenGraph／meta description／
<title>／<h1> 其中之一有內容，就必須組成 partial_success 結果繼續往下走，
而不是回報「網頁無法開啟」。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.content_extractor import (
    extract_content_from_html,
    extract_opengraph_metadata,
    extract_product_from_json_ld,
    extract_with_beautifulsoup_fallback,
)
from src.errors import ContentExtractionEmptyError
from src.result_formatter import build_failed_link_result_payload, build_link_result_payload


_RICH_PRODUCT_HTML = """
<html>
<head>
<title>【超值優惠】測試魚油 - 測試品牌官網</title>
<meta property="og:title" content="測試魚油 - 測試品牌官網" />
<script type="application/ld+json">
{
  "@context": "https://schema.org/",
  "@type": "Product",
  "name": "測試頂級魚油(旗艦加大120粒)",
  "sku": "1234567890",
  "image": ["https://example.com/product.jpg"],
  "description": "本產品採用高濃度Omega-3配方，每顆含有EPA與DHA共960毫克，長期食用有助於維持health。",
  "brand": {"@type": "Brand", "name": "測試生醫"}
}
</script>
</head>
<body>
<nav>首頁 商品 關於我們</nav>
<article>
<h1>測試頂級魚油(旗艦加大120粒)</h1>
<p>本產品採用高濃度Omega-3配方，每顆含有EPA與DHA共960毫克。此外還有豐富的維生素E作為抗氧化劑，適合長期保養使用，建議每日一顆搭配飲食食用，避免與其他油脂類保健品同時大量攝取。</p>
<p>產地來自挪威深海魚類，通過重金屬檢驗，適合關心心血管健康的族群長期食用。</p>
</article>
<footer>版權所有</footer>
</body>
</html>
"""

_SPARSE_PRODUCT_HTML = """
<html>
<head>
<title>測試商品頁</title>
<meta property="og:title" content="測試品牌 測試商品名稱" />
<meta property="og:description" content="這是簡短的商品描述，內容不多。" />
<meta name="description" content="這是簡短的商品描述，內容不多。" />
</head>
<body>
<nav>導覽列 導覽列 導覽列</nav>
<header>頁首</header>
<h1>測試商品名稱</h1>
<footer>頁尾版權所有</footer>
</body>
</html>
"""

_TRULY_EMPTY_HTML = """
<html>
<head></head>
<body><nav>導覽列</nav><footer>頁尾</footer></body>
</html>
"""

_JSON_LD_PRODUCT_HTML = """
<html>
<head>
<script type="application/ld+json">
{
  "@context": "https://schema.org/",
  "@type": "Product",
  "name": "測試魚油商品",
  "sku": "SKU-001",
  "image": ["https://example.com/a.jpg", "https://example.com/b.jpg"],
  "description": "這是完整的商品描述文字，內容需要足夠長才能通過最小文字長度的門檻測試，確保 JSON-LD Product 節點本身也可以成為主要的正文來源，這裡再補充幾句話讓長度更充足一些。",
  "brand": {"@type": "Brand", "name": "測試品牌"}
}
</script>
</head>
<body><p>一般內容。</p></body>
</html>
"""

_NO_JSON_LD_HTML = """
<html>
<head><title>一般文章頁</title></head>
<body>
<article>
<h1>一般文章頁</h1>
<p>這是一篇完全沒有 JSON-LD 結構化資料的一般文章，內容長度足夠通過最小文字長度門檻，用來確認沒有 JSON-LD 時不會被視為失敗。</p>
<p>這裡再補充第二段文字，確保正文的總長度足夠長，可以穩定通過 trafilatura 與 BeautifulSoup 兩種 fallback 策略各自的內部品質判斷。</p>
</article>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 測項 1：HTTP 200 + Trafilatura 有正文 → success
# ---------------------------------------------------------------------------


def test_success_when_trafilatura_extracts_enough_text():
    result = extract_content_from_html(_RICH_PRODUCT_HTML, url="https://example.com/product")

    assert result["extraction_status"] == "success"
    assert len(result["text"]) >= 80


# ---------------------------------------------------------------------------
# 測項 2：HTTP 200 + Trafilatura 空 + HTML h1/meta 有商品資訊 → partial_success
# ---------------------------------------------------------------------------


def test_partial_success_when_main_extraction_empty_but_metadata_available():
    result = extract_content_from_html(_SPARSE_PRODUCT_HTML, url="https://example.com/sparse")

    assert result["extraction_status"] == "partial_success"
    assert result["method"] == "metadata_fallback"
    assert result["text"].strip()
    assert "測試商品名稱" in result["text"] or "測試商品名稱" in result["title"]


def test_truly_empty_page_raises_content_extraction_empty_error():
    """所有層都真的拿不到任何內容時，才允許判定為擷取失敗，且必須是
    ContentExtractionEmptyError（與 HTTP fetch 失敗明確區分）。
    """
    import pytest

    with pytest.raises(ContentExtractionEmptyError):
        extract_content_from_html(_TRULY_EMPTY_HTML, url="https://example.com/empty")


# ---------------------------------------------------------------------------
# 測項 5／6：JSON-LD Product 可正確取得 product/brand；不存在時不失敗
# ---------------------------------------------------------------------------


def test_json_ld_product_extracts_brand_and_product_name():
    result = extract_product_from_json_ld(_JSON_LD_PRODUCT_HTML)

    assert result is not None
    assert result["product_name"] == "測試魚油商品"
    assert result["brand_name"] == "測試品牌"
    assert result["sku"] == "SKU-001"
    assert len(result["product_images"]) == 2


def test_content_extraction_succeeds_via_json_ld_product_when_description_long_enough():
    result = extract_content_from_html(_JSON_LD_PRODUCT_HTML, url="https://example.com/product2")

    assert result["extraction_status"] == "success"
    assert result["brand_name"] == "測試品牌"
    assert result["product_name"] == "測試魚油商品"


def test_no_json_ld_does_not_fail_extraction():
    """頁面真的沒有 JSON-LD 時，不得視為失敗，改用其他層繼續萃取。"""
    assert extract_product_from_json_ld(_NO_JSON_LD_HTML) is None

    result = extract_content_from_html(_NO_JSON_LD_HTML, url="https://example.com/article")

    assert result["extraction_status"] == "success"
    assert result["brand_name"] is None
    assert result["product_name"] is None


# ---------------------------------------------------------------------------
# 測項 7／8：OpenGraph title／DOM h1 可作為 fallback
# ---------------------------------------------------------------------------


def test_opengraph_title_available_as_fallback_source():
    metadata = extract_opengraph_metadata(_SPARSE_PRODUCT_HTML)

    assert metadata["og_title"] == "測試品牌 測試商品名稱"
    assert metadata["og_description"] == "這是簡短的商品描述，內容不多。"


def test_dom_h1_available_as_fallback_source():
    metadata = extract_opengraph_metadata(_SPARSE_PRODUCT_HTML)

    assert metadata["dom_h1"] == "測試商品名稱"

    # 完全沒有 OpenGraph／meta description，只剩 <h1> 時，partial_success
    # 仍必須能組出結果。
    html_only_h1 = "<html><head><title></title></head><body><h1>只有標題的商品頁</h1></body></html>"
    result = extract_content_from_html(html_only_h1, url="https://example.com/only-h1")
    assert result["extraction_status"] == "partial_success"
    assert "只有標題的商品頁" in result["text"]


# ---------------------------------------------------------------------------
# 測項 10：品牌官網來源不得標記成 TFDA
# ---------------------------------------------------------------------------


def test_brand_website_source_not_marked_as_tfda():
    payload = build_link_result_payload(
        original_url="https://example.com/product",
        normalized_url="https://example.com/product",
        final_url="https://example.com/product",
        title="測試商品",
        text="測試內容" * 30,
        extraction_method="trafilatura_precision",
        removed_query_params=[],
        status_code=200,
        content_type="text/html",
        boilerplate_removed=False,
        removed_sections=[],
        embedded_images=[],
        result_text_file=None,
        result_json_file=None,
        extraction_status="success",
        brand_name="測試品牌",
        product_name="測試商品",
    )

    assert payload["source"]["source_type"] == "brand_website"
    assert payload["source"]["source_type"] != "tfda"
    assert "TFDA" not in payload["source"]["source_type"]


# ---------------------------------------------------------------------------
# 測項 3／4：HTTP 403／timeout → fetch_failed（透過 result_formatter 的
# failure_category 分類確認，不需要真的發出網路請求）
# ---------------------------------------------------------------------------


def test_http_403_maps_to_fetch_failed_category():
    payload = build_failed_link_result_payload(
        original_url="https://example.com/blocked",
        normalized_url="https://example.com/blocked",
        error_type="http_status_error",
        message="HTTP request failed with status code 403.",
    )

    assert payload["error"]["failure_category"] == "fetch_failed"


def test_timeout_maps_to_fetch_failed_category():
    payload = build_failed_link_result_payload(
        original_url="https://example.com/slow",
        normalized_url="https://example.com/slow",
        error_type="timeout_error",
        message="Request timed out after connect=5s, read=30s.",
    )

    assert payload["error"]["failure_category"] == "fetch_failed"


def test_content_extraction_empty_is_not_fetch_failed_category():
    """HTTP 已成功但抽不出內容，不得被歸類成 fetch_failed。"""
    payload = build_failed_link_result_payload(
        original_url="https://example.com/thin",
        normalized_url="https://example.com/thin",
        error_type="content_extraction_empty",
        message="Unable to extract enough readable page content.",
    )

    assert payload["error"]["failure_category"] == "content_extraction_empty"
    assert payload["error"]["failure_category"] != "fetch_failed"


# ---------------------------------------------------------------------------
# 測項 9：embedded image 單張失敗不使整體失敗
# ---------------------------------------------------------------------------


def test_single_broken_embedded_image_does_not_fail_overall_extraction():
    """embedded_image_extractor 對缺少可用屬性（例如沒有 src）的圖片標籤，
    只會略過該候選，不得丟出例外中斷整個網址分析。
    """
    from src.embedded_image_extractor import extract_embedded_images

    html = """
    <html><body>
    <article>
      <h1>測試商品文章標題</h1>
      <p>這是足夠長的商品說明文字，確保正文萃取本身可以成功，不受圖片候選評分影響，內容需要達到最小長度門檻。</p>
      <img />
      <img src="https://example.com/product-photo.jpg" alt="保健食品成分說明圖" width="800" height="600" />
    </article>
    </body></html>
    """

    images = extract_embedded_images(html=html, base_url="https://example.com/product", article_text="測試商品文章標題")

    assert isinstance(images, list)
