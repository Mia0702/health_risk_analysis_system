import unittest

from src.url_normalizer import normalize_url


class UrlNormalizerTests(unittest.TestCase):
    def test_removes_utm_source_and_keeps_regular_query(self):
        result = normalize_url("https://example.com/article?id=123&utm_source=newsletter")

        self.assertEqual(result["normalized_url"], "https://example.com/article?id=123")
        self.assertEqual(result["removed_query_params"], ["utm_source"])

    def test_removes_yahoo_tracking_params_and_fragment(self):
        result = normalize_url(
            "https://tw.news.yahoo.com/story?id=123&guccounter=1"
            "&guce_referrer=a#section"
        )

        self.assertEqual(result["normalized_url"], "https://tw.news.yahoo.com/story?id=123")
        self.assertEqual(result["removed_query_params"], ["guccounter", "guce_referrer"])

    def test_preserves_non_tracking_query_params(self):
        result = normalize_url("https://example.com/product?id=123&color=blue")

        self.assertEqual(
            result["normalized_url"],
            "https://example.com/product?id=123&color=blue",
        )
        self.assertEqual(result["removed_query_params"], [])


if __name__ == "__main__":
    unittest.main()
