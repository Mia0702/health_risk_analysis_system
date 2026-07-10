# Link Tool

Link Tool fetches webpages, extracts readable text, and identifies embedded image candidates for optional downstream analysis.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Responsibilities

- Validate and normalize HTTP/HTTPS URLs.
- Fetch HTML with retry and timeout behavior.
- Extract readable article text.
- Remove or flag low-value boilerplate where possible.
- Identify embedded image candidates for Research Pipeline link-image analysis.
- Return structured JSON payloads.

## Extraction Strategy

The tool may use JSON-LD article data, Trafilatura, and BeautifulSoup fallback extraction depending on page structure and dependencies.

## Embedded Images

`embedded_images` entries can include:

- `image_url`
- `alt_text`
- `title_text`
- `caption`
- `nearby_text`
- `location_hint`
- `is_candidate_for_analysis`
- `candidate_score`
- `candidate_reasons`

CSS background images are not a primary target in the current implementation.

## CLI

```powershell
python main.py --url "https://example.com/article"
```

## Python Usage

```python
from src.link_analysis_service import analyze_link

result = analyze_link("https://example.com/article")
print(result["content"]["text"])
print(result["embedded_images"])
```

## Agent Tool

```python
from tools.link_analysis_tool import analyze_link_tool

result = analyze_link_tool("https://example.com/article")
```

## Outputs

Generated text and JSON files are written under `outputs/` and should not be committed.

## Limitations

- JavaScript-heavy pages may not extract correctly.
- PDF and unsupported content types return failed payloads.
- Webpage extraction can include missing or noisy text.
