import unittest

from src.content_extractor import (
    extract_article_from_json_ld,
    extract_content_from_html,
)


class ContentExtractorTests(unittest.TestCase):
    def test_extracts_news_article_from_json_ld(self):
        html = """
        <html>
          <head>
            <script type="application/ld+json">
            {
              "@context": "https://schema.org",
              "@type": "NewsArticle",
              "headline": "測試新聞標題",
              "articleBody": "這是第一段正文。這是第二段正文。這段文字足夠長，可以通過最小正文長度門檻，用來確認 JSON-LD 的 articleBody 會被優先抽取。"
            }
            </script>
          </head>
          <body><article>這段不應該優先被使用。</article></body>
        </html>
        """

        result = extract_article_from_json_ld(html)

        self.assertIsNotNone(result)
        self.assertEqual(result["method"], "json_ld_article_body")
        self.assertEqual(result["title"], "測試新聞標題")
        self.assertIn("這是第一段正文", result["text"])

    def test_extract_content_prefers_json_ld(self):
        html = """
        <html>
          <head>
            <script type="application/ld+json">
            {
              "@context": "https://schema.org",
              "@graph": [
                {
                  "@type": ["Thing"]
                },
                {
                  "@type": ["NewsArticle", "Article"],
                  "headline": "Graph 新聞",
                  "articleBody": "Graph 文章正文足夠長，應該被辨識為 JSON-LD NewsArticle 的 articleBody，並且優先於頁面中的其他文字內容。這裡再補充一段正文，確保文字長度足以通過最小門檻。"
                }
              ]
            }
            </script>
          </head>
          <body><main>fallback 內容不應該優先出現。</main></body>
        </html>
        """

        result = extract_content_from_html(html)

        self.assertEqual(result["method"], "json_ld_article_body")
        self.assertIn("Graph 文章正文", result["text"])

    def test_trafilatura_or_beautifulsoup_fallback_without_json_ld(self):
        html = """
        <html>
          <head><title>一般文章</title></head>
          <body>
            <article>
              <h1>一般文章</h1>
              <p>這是一篇沒有 JSON-LD 的一般文章正文，文字長度足夠用來測試 fallback 流程。</p>
              <p>如果 trafilatura 能擷取，會使用 precision；否則會使用 BeautifulSoup fallback。</p>
            </article>
          </body>
        </html>
        """

        result = extract_content_from_html(html)

        self.assertIn(
            result["method"],
            {"trafilatura_precision", "beautifulsoup_fallback"},
        )
        self.assertIn("一般文章", result["text"])


if __name__ == "__main__":
    unittest.main()
