import unittest

from config.settings import MAX_TEXT_LENGTH
from src.text_cleaner import clean_extracted_text, trim_boilerplate_sections


class TextCleanerTests(unittest.TestCase):
    def test_collapses_extra_blank_lines_and_spaces(self):
        text = "  第一段   文字\n\n\n\n第二段\t文字  "
        self.assertEqual(clean_extracted_text(text), "第一段 文字\n\n第二段 文字")

    def test_truncates_long_text(self):
        cleaned = clean_extracted_text("A" * (MAX_TEXT_LENGTH + 100))
        self.assertEqual(len(cleaned), MAX_TEXT_LENGTH)

    def test_trims_late_boilerplate_section(self):
        text = (
            "這是主要正文第一段，內容需要足夠長以建立裁切位置。\n"
            "這是主要正文第二段，仍然是文章本身的重要資訊。\n"
            "這是主要正文第三段，讓後面的推薦列表位於文本後半段。\n"
            "更多東森新聞報導\n"
            "推薦文章一\n"
            "推薦文章二"
        )

        result = trim_boilerplate_sections(text)

        self.assertTrue(result["boilerplate_removed"])
        self.assertEqual(result["removed_sections"], ["更多東森新聞報導"])
        self.assertNotIn("推薦文章一", result["text"])

    def test_does_not_trim_early_heading(self):
        text = (
            "延伸閱讀\n"
            "這裡是在正文開頭提到的詞，不應該被視為頁尾推薦區。\n"
            "主要正文持續出現，這段內容應保留。\n"
            "更多正文內容，確認裁切規則不會太激進。"
        )

        result = trim_boilerplate_sections(text)

        self.assertFalse(result["boilerplate_removed"])
        self.assertIn("主要正文持續出現", result["text"])


if __name__ == "__main__":
    unittest.main()
