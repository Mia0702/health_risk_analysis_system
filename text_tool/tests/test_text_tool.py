import unittest

from config.settings import MAX_TEXT_LENGTH
from src.result_formatter import build_text_result_payload
from src.text_analysis_service import analyze_text
from src.text_cleaner import clean_user_text
from src.text_validator import validate_text_input


class TextToolTests(unittest.TestCase):
    def test_empty_string_raises_value_error(self):
        with self.assertRaises(ValueError):
            validate_text_input("")

    def test_whitespace_only_raises_value_error(self):
        with self.assertRaises(ValueError):
            validate_text_input("   \n\t  ")

    def test_non_string_raises_type_error(self):
        with self.assertRaises(TypeError):
            validate_text_input(123)

    def test_too_long_string_raises_value_error(self):
        with self.assertRaises(ValueError):
            validate_text_input("a" * (MAX_TEXT_LENGTH + 1))

    def test_clean_user_text_merges_extra_blank_lines(self):
        text = "  第一段\r\n\r\n\r\n\r\n第二段  "
        self.assertEqual(clean_user_text(text), "第一段\n\n第二段")

    def test_build_text_result_payload_fields_are_correct(self):
        validation_metadata = {
            "original_text": "  測試文字  ",
            "stripped_text": "測試文字",
            "original_character_count": 8,
            "stripped_character_count": 4,
        }

        payload = build_text_result_payload(
            validation_metadata=validation_metadata,
            cleaned_text="測試文字",
            result_text_file="outputs/test_text_result.txt",
            result_json_file="outputs/test_text_result.json",
        )

        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["source"]["tool"], "text_tool")
        self.assertEqual(payload["source"]["type"], "user_text")
        self.assertEqual(payload["input"]["original_text"], "  測試文字  ")
        self.assertEqual(payload["content"]["text"], "測試文字")
        self.assertEqual(payload["content"]["cleaned_character_count"], 4)
        self.assertEqual(
            payload["outputs"]["result_text_file"],
            "outputs/test_text_result.txt",
        )

    def test_analyze_text_without_outputs_returns_payload(self):
        payload = analyze_text(
            "  吃這款維生素 V666 可以多活十年。\n\n\n研究指出真的有效。  ",
            save_outputs=False,
        )

        self.assertEqual(payload["status"], "success")
        self.assertEqual(
            payload["content"]["text"],
            "吃這款維生素 V666 可以多活十年。\n\n研究指出真的有效。",
        )
        self.assertIsNone(payload["outputs"]["result_text_file"])
        self.assertIsNone(payload["outputs"]["result_json_file"])


if __name__ == "__main__":
    unittest.main()
