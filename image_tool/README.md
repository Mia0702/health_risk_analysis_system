# Image Tool

Image Tool analyzes image input and extracts text or visual claim information for downstream semantic extraction.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Responsibilities

- Load local image files.
- Validate image paths and supported formats.
- Run image analysis through the configured engine.
- Return OCR or vision-derived text in a structured payload.
- Save optional JSON and text outputs.

## Engines

The project may use OpenAI Vision and OCR-related workflows depending on configuration and installed dependencies. OpenAI-backed analysis requires `OPENAI_API_KEY`.

## CLI

```powershell
python main.py inputs/test.jpg --engine openai_vision
python main.py inputs/test.jpg --engine easyocr --auto-select
```

## Python Usage

```python
from src.image_analysis_service import analyze_image

payload = analyze_image("inputs/test.jpg", engine="openai_vision")
print(payload["ocr_result"]["text"])
```

## Agent Tool

```python
from tools.image_analysis_tool import analyze_product_image_tool

payload = analyze_product_image_tool("inputs/test.jpg")
```

## Outputs

Generated outputs are written under `outputs/`. Preprocessed images, evaluation reports, and analysis JSON files should not be committed.

## Notes

Image OCR can be incomplete. Use results as preliminary signals and review the original image when accuracy matters.
