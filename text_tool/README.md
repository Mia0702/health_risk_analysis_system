# Text Tool

Text Tool validates and packages direct user text for downstream semantic extraction and pipeline use.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Responsibilities

- Accept direct text input.
- Validate non-empty content.
- Clean and normalize text lightly.
- Return a JSON payload with `content.text`.
- Optionally save text and JSON outputs.

## CLI

```powershell
python main.py --text "This product can cure diabetes."
```

## Python Usage

```python
from src.text_analysis_service import analyze_text

result = analyze_text("This product can cure diabetes.")
print(result["content"]["text"])
```

## Agent Tool

```python
from tools.text_analysis_tool import analyze_text_tool

result = analyze_text_tool("This product can cure diabetes.")
```

## Outputs

Generated files are written under `outputs/` when saving is enabled. Do not commit generated outputs.
