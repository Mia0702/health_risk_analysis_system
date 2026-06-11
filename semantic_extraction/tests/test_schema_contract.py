import unittest

from extraction.schemas import (
    ExtractedInformation,
    RawContent,
    SemanticExtractionResult,
    SourceInfo,
)


class SemanticExtractionSchemaTest(unittest.TestCase):
    def test_default_output_shape(self):
        result = SemanticExtractionResult(
            source=SourceInfo(tool="image_tool", type="image_ocr_text"),
            raw_content=RawContent(text="sample text"),
            extracted_information=ExtractedInformation(),
        )

        payload = result.model_dump(mode="json")

        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["source"]["tool"], "image_tool")
        self.assertEqual(payload["raw_content"]["text"], "sample text")
        self.assertEqual(payload["extracted_information"]["entities"]["products"], [])
        self.assertEqual(payload["extracted_information"]["claims"], [])
        self.assertEqual(payload["extracted_information"]["evidence_mentions"], [])
        self.assertIsNone(
            payload["extracted_information"]["label_information"]["contact_info"]["phone"]
        )


if __name__ == "__main__":
    unittest.main()
