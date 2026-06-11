import unittest

from src.url_validator import validate_url


class UrlValidatorTests(unittest.TestCase):
    def test_accepts_http_and_https_urls(self):
        self.assertEqual(validate_url(" https://example.com/a "), "https://example.com/a")
        self.assertEqual(validate_url("http://example.com"), "http://example.com")

    def test_rejects_empty_url(self):
        with self.assertRaises(ValueError):
            validate_url("")

    def test_rejects_missing_scheme(self):
        with self.assertRaises(ValueError):
            validate_url("example.com/article")

    def test_rejects_non_http_scheme(self):
        with self.assertRaises(ValueError):
            validate_url("ftp://example.com/file")


if __name__ == "__main__":
    unittest.main()
