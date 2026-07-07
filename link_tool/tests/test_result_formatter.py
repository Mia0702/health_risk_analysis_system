import unittest

from src.result_formatter import (
    build_failed_link_result_payload,
    build_link_result_payload,
)


class ResultFormatterTests(unittest.TestCase):
    def test_success_payload_shape(self):
        payload = build_link_result_payload(
            original_url="https://example.com?utm_source=x&id=123",
            normalized_url="https://example.com?id=123",
            final_url="https://example.com",
            title="Title",
            text="Body",
            extraction_method="trafilatura",
            removed_query_params=["utm_source"],
            status_code=200,
            content_type="text/html; charset=utf-8",
            boilerplate_removed=True,
            removed_sections=["更多東森新聞報導"],
            embedded_images=[
                {
                    "image_url": "https://example.com/banner.jpg",
                    "alt_text": "保健食品推薦",
                    "title_text": None,
                    "caption": None,
                    "nearby_text": None,
                    "location_hint": "article_body",
                    "width": 800,
                    "height": 450,
                    "is_candidate_for_analysis": True,
                    "candidate_score": 0.77,
                    "candidate_reasons": ["inside_article_body", "large_image"],
                }
            ],
            result_text_file="outputs/example_result.txt",
            result_json_file="outputs/example_result.json",
        )

        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["source"]["tool"], "link_tool")
        self.assertEqual(payload["input"]["normalized_url"], "https://example.com?id=123")
        self.assertEqual(payload["request_metadata"]["http_status_code"], 200)
        self.assertTrue(payload["cleanup_metadata"]["boilerplate_removed"])
        self.assertEqual(payload["cleanup_metadata"]["removed_sections"], ["更多東森新聞報導"])
        self.assertEqual(len(payload["embedded_images"]), 1)
        self.assertEqual(payload["content"]["text"], "Body")

    def test_failed_payload_shape(self):
        payload = build_failed_link_result_payload(
            original_url="https://example.com",
            normalized_url="https://example.com",
            error_type="timeout_error",
            message="Read timed out after 30 seconds",
        )

        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["error"]["type"], "timeout_error")
        self.assertEqual(payload["error"]["message"], "Read timed out after 30 seconds")

    def test_unsupported_content_type_failed_payload_shape(self):
        payload = build_failed_link_result_payload(
            original_url="https://example.com/file.pdf",
            normalized_url="https://example.com/file.pdf",
            error_type="unsupported_content_type",
            message="Unsupported content type: application/pdf",
        )

        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["error"]["type"], "unsupported_content_type")

    def test_invalid_url_failed_payload_shape(self):
        payload = build_failed_link_result_payload(
            original_url="example.com",
            normalized_url=None,
            error_type="invalid_url",
            message="URL must start with http:// or https://.",
        )

        self.assertEqual(payload["status"], "failed")
        self.assertIsNone(payload["input"]["normalized_url"])
        self.assertEqual(payload["error"]["type"], "invalid_url")


if __name__ == "__main__":
    unittest.main()
