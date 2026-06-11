import unittest

import requests

from src.page_fetcher import build_retry_session


class PageFetcherTests(unittest.TestCase):
    def test_build_retry_session_returns_requests_session(self):
        session = build_retry_session()

        self.assertIsInstance(session, requests.Session)


if __name__ == "__main__":
    unittest.main()
