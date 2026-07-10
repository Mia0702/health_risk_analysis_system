# Semantic Extraction

Semantic Extraction converts cleaned text from tools into structured health-claim information.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Responsibilities

- Accept text from text, image, speech, or link tools.
- Extract entities, claims, evidence mentions, and label information.
- Return a schema-aligned JSON payload.
- Save optional semantic extraction output.

## Environment

OpenAI-backed extraction requires:

```text
OPENAI_API_KEY=your_openai_api_key_here
```

## Structured Output

The module uses Pydantic schemas in `extraction/schemas.py` to define expected output structure.

Key fields:

- `extracted_information.entities`
- `extracted_information.claims`
- `extracted_information.evidence_mentions`
- `extracted_information.label_information`

## CLI

```powershell
python main.py --text "This product can cure diabetes."
python main.py --text-file inputs/sample.txt
```

## Python Usage

```python
from extraction.semantic_extraction_service import extract_semantic_information

result = extract_semantic_information(
    text="This product can cure diabetes.",
    source_tool="text_tool",
    source_type="text",
)
```

## Agent Tool

```python
from tools.semantic_extraction_tool import extract_semantic_information_tool

result = extract_semantic_information_tool(
    text="This product can cure diabetes.",
    source_tool="text_tool",
    source_type="text",
)
```

## Outputs

Output JSON files are written under `outputs/` when saving is enabled.

## Safety Notes

Semantic extraction can miss context or over-extract claims. Downstream stages should treat extracted information as a preliminary representation, not as a final judgment.
