# Research Pipeline

Research Pipeline is the integration layer that routes text, image, speech, and link input through the appropriate tool, runs semantic extraction, and optionally adds claim detection, knowledge retrieval, and link embedded image analysis.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Module Overview

The pipeline provides one service entry point: `run_research_pipeline()`. The CLI wraps this service for local testing and demo workflows.

## Supported Input Types

- `text`: direct user text.
- `image`: local image file path.
- `speech`: local audio file path.
- `link`: webpage URL.

## Pipeline Flow

```text
input validation
  -> source tool
  -> analysis text extraction
  -> semantic extraction
  -> optional claim detection
  -> optional link embedded image stage
  -> optional knowledge retrieval
  -> pipeline JSON output
```

## Semantic Extraction Stage

Semantic Extraction receives cleaned text and returns structured information such as entities, label information, claims, evidence mentions, and possible red flags.

This stage may require `OPENAI_API_KEY`.

## Claim Detection Stage

Claim Detection scans the source text for suspicious claim keywords after semantic extraction. It returns:

```json
{
  "enabled": true,
  "status": "found | not_found | failed",
  "result": {},
  "error": null
}
```

Failure in this stage should not stop the whole pipeline.

## Knowledge Retrieval Stage

Knowledge Retrieval is optional and can query interaction data after Semantic Extraction. It supports `local_csv` by default and optional `neo4j`.

```powershell
python main.py --type text --text "product alpha with drug beta" --include-knowledge-retrieval
```

`not_found` means no match was found in the current dataset. It does not prove safety.

## Link Embedded Image Stage

For link input, `--include-link-images` enables candidate embedded image analysis:

1. Extract embedded image candidates from the webpage.
2. Select likely useful images.
3. Download selected images.
4. Run the image tool and semantic extraction on OCR text.
5. Merge link text and image semantics.

## CLI Usage

```powershell
python main.py --type text --text "This product can cure diabetes." --include-claim-detection
python main.py --type image --image-path "../image_tool/inputs/test.jpg"
python main.py --type speech --audio-path "../speech_tool/inputs/test_claim.m4a"
python main.py --type link --url "https://example.com/article"
python main.py --type link --url "https://example.com/article" --include-link-images
python main.py --type text --text "product alpha with drug beta" --include-knowledge-retrieval --knowledge-adapter local_csv
```

## Output JSON Structure

Pipeline output includes:

```json
{
  "status": "success",
  "pipeline": {},
  "original_input": {},
  "tool_stage": {},
  "semantic_extraction_stage": {},
  "claim_detection_stage": {},
  "link_embedded_image_stage": {},
  "combined_semantic_result": {},
  "knowledge_retrieval_stage": {},
  "outputs": {}
}
```

Failed payloads include an `error` object and may still include recoverable stages such as claim detection when available.

## Failure and Fallback Behavior

- Input validation errors return `status: failed`.
- Tool or semantic extraction failures return a failed payload instead of raising to the CLI.
- Claim detection and knowledge retrieval failures are recorded in their stages and should not abort the pipeline when they are optional.
- Neo4j failures can fall back to Local CSV where supported.
- Missing data should never be described as proof of safety.
