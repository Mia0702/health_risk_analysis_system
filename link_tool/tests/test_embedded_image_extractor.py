import unittest

from src.embedded_image_extractor import extract_embedded_images


BASE_URL = "https://example.com/articles/page.html"


class EmbeddedImageExtractorTests(unittest.TestCase):
    def test_extracts_basic_img_src(self):
        images = extract_embedded_images(
            '<article><img src="https://cdn.example.com/a.jpg" alt="產品圖"></article>',
            BASE_URL,
        )

        self.assertEqual(images[0]["image_url"], "https://cdn.example.com/a.jpg")
        self.assertEqual(images[0]["alt_text"], "產品圖")

    def test_extracts_lazy_data_src(self):
        images = extract_embedded_images(
            '<article><img data-src="/images/lazy.jpg" alt="健康食品"></article>',
            BASE_URL,
        )

        self.assertEqual(images[0]["image_url"], "https://example.com/images/lazy.jpg")

    def test_extracts_last_srcset_candidate(self):
        images = extract_embedded_images(
            '<article><img srcset="/small.jpg 300w, /large.jpg 900w"></article>',
            BASE_URL,
        )

        self.assertEqual(images[0]["image_url"], "https://example.com/large.jpg")

    def test_extracts_picture_source_srcset(self):
        html = """
        <picture>
          <source srcset="/medium.jpg 400w, /hero.jpg 900w">
          <img alt="研究圖表">
        </picture>
        """

        images = extract_embedded_images(html, BASE_URL)

        self.assertEqual(images[0]["image_url"], "https://example.com/hero.jpg")

    def test_relative_url_becomes_absolute_url(self):
        images = extract_embedded_images('<img src="../img/product.jpg">', BASE_URL)

        self.assertEqual(images[0]["image_url"], "https://example.com/img/product.jpg")

    def test_extracts_figcaption(self):
        html = """
        <article>
          <figure>
            <img src="/claim.jpg">
            <figcaption>醫師推薦的維生素成分表</figcaption>
          </figure>
        </article>
        """

        images = extract_embedded_images(html, BASE_URL)

        self.assertEqual(images[0]["caption"], "醫師推薦的維生素成分表")
        self.assertIn("caption_contains_claim_keyword", images[0]["candidate_reasons"])

    def test_logo_is_ignored(self):
        images = extract_embedded_images(
            '<header><img src="/assets/logo.png" width="800" height="400"></header>',
            BASE_URL,
        )

        self.assertFalse(images[0]["is_candidate_for_analysis"])
        self.assertEqual(
            images[0]["candidate_reasons"],
            ["ignored_decorative_or_tracking_image"],
        )

    def test_large_article_image_is_candidate(self):
        images = extract_embedded_images(
            '<article><img src="/hero.jpg" width="800" height="450"></article>',
            BASE_URL,
        )

        self.assertTrue(images[0]["is_candidate_for_analysis"])
        self.assertIn("inside_article_body", images[0]["candidate_reasons"])
        self.assertIn("large_image", images[0]["candidate_reasons"])

    def test_alt_or_nearby_keyword_increases_score(self):
        html = """
        <article>
          <p>專家推薦這款保健食品，宣稱可以改善健康。</p>
          <img src="/small-product.jpg" alt="維生素功效圖">
        </article>
        """

        images = extract_embedded_images(html, BASE_URL)

        self.assertTrue(images[0]["is_candidate_for_analysis"])
        self.assertIn("alt_text_contains_claim_keyword", images[0]["candidate_reasons"])

    def test_article_body_image_with_nearby_keyword_and_unknown_size_is_candidate(self):
        html = """
        <article>
          <p>附近文字提到醫師與研究，這是一則風險宣稱文案。</p>
          <img src="/inline.jpg">
        </article>
        """

        images = extract_embedded_images(html, BASE_URL)

        self.assertTrue(images[0]["is_candidate_for_analysis"])
        self.assertIn(
            "body_image_nearby_text_claim_keyword",
            images[0]["candidate_reasons"],
        )
        self.assertGreaterEqual(images[0]["candidate_score"], 0.45)

    def test_deduplicates_image_url_and_keeps_higher_score(self):
        html = """
        <main>
          <img src="/same.jpg" width="100" height="80">
          <article>
            <img src="/same.jpg" width="800" height="450" alt="保健食品推薦">
          </article>
        </main>
        """

        images = extract_embedded_images(html, BASE_URL)

        self.assertEqual(len(images), 1)
        self.assertTrue(images[0]["is_candidate_for_analysis"])
        self.assertIn("large_image", images[0]["candidate_reasons"])


if __name__ == "__main__":
    unittest.main()
