# Research Pipeline v2

Research Pipeline v2 is the integration layer for four tools and `semantic_extraction`.

It keeps the existing text/image/speech/link behavior, and adds optional link embedded image analysis for link inputs.

## What It Does

- `text` -> `text_tool` -> `semantic_extraction`
- `image` -> `image_tool` -> `semantic_extraction`
- `speech` -> `speech_tool` -> `semantic_extraction`
- `link` -> `link_tool` -> `semantic_extraction`

The first version handles one input at a time and returns a unified pipeline JSON payload.

## What It Does Not Do

- No database lookup
- No knowledge graph
- No RAG
- No credibility analysis
- No report generation
- No `link_tool` embedded image chaining

## Prerequisites

The following sibling projects must exist in the same workspace:

- `text_tool/`
- `image_tool/`
- `speech_tool/`
- `link_tool/`
- `semantic_extraction/`

Expected layout:

```text
workspace/
├── text_tool/
├── image_tool/
├── speech_tool/
├── link_tool/
├── semantic_extraction/
└── research_pipeline/
```

Create a `.env` file in the `research_pipeline` project root:

```text
OPENAI_API_KEY=your_api_key_here
```

Do not commit real API keys or write them into source code. `main.py` loads this
file at startup so `image_tool`, `speech_tool`, and `semantic_extraction` can
read `OPENAI_API_KEY` from the same process environment.

## CLI Examples

```powershell
python main.py --type text --text "吃這款新研發的維生素 V666 可以多活十年。"
```

```powershell
python main.py --type image --image-path "../image_tool/inputs/test.jpg"
```

```powershell
python main.py --type speech --audio-path "../speech_tool/inputs/test_claim.m4a"
```

```powershell
python main.py --type link --url "https://example.com/article"
```

```powershell
python main.py --type link --url "https://example.com/article" --include-link-images
```

## Link Embedded Image Analysis - Pipeline v2

When `--include-link-images` is enabled for `--type link`, the pipeline will:

- call `link_tool` and read `embedded_images`
- select candidate images where `is_candidate_for_analysis == true` and `candidate_score >= 0.5`
- download up to 3 candidate images into `outputs/downloaded_link_images`
- run `image_tool` with OpenAI Vision on each downloaded image
- extract `ocr_result.text` from the image tool output
- run `semantic_extraction` on the OCR text
- merge link text and embedded image semantics into `combined_semantic_result`

When not enabled, `link` input keeps the original v1 behavior and does not download or analyze embedded images.

## Python Service Example

```python
from src.research_pipeline_service import run_research_pipeline

result = run_research_pipeline(
    input_type="text",
    text="研究指出這款保健食品可以根治糖尿病。"
)

print(
    result["semantic_extraction_stage"]
          ["semantic_result"]
          ["extracted_information"]
          ["claims"]
)
```

## Agent Tool Example

```python
from tools.research_pipeline_tool import analyze_multimodal_input_tool

result = analyze_multimodal_input_tool(
    input_type="link",
    url="https://example.com/article"
)
```

## Output

Pipeline JSON files are written to:

```text
outputs/<stem>_pipeline_result.json
```

If `--include-link-images` is enabled, downloaded link images are saved in:

```text
outputs/downloaded_link_images/
```

When no output stem is supplied, the pipeline uses a timestamp-based stem.
## Knowledge Retrieval v0.1

Knowledge Retrieval can be enabled after Semantic Extraction to look up possible health interactions from the local CSV dataset.

CLI:

```powershell
python main.py --type text --text "product alpha with drug beta" --include-knowledge-retrieval
```

Python:

```python
result = run_research_pipeline(
    input_type="text",
    text="product alpha with drug beta",
    include_knowledge_retrieval=True,
)
```

The output contains:

```python
result["knowledge_retrieval_stage"]
```

Stage status values include `disabled`, `partial`, `not_found`, `failed`, and `unavailable`. `not_found` only means the Local CSV Adapter found no matching interaction; it does not mean the input is safe.
