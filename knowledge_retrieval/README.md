# Knowledge Retrieval v0.1

This module provides a local knowledge retrieval layer for health ingredient, food, drug, and supplement interactions.

## Purpose

- Load and normalize a health interaction CSV.
- Query ingredient/food/drug interactions from local data.
- Return unified JSON results for integration with Semantic Extraction and Research Pipeline.

## CSV data format

The source file is `data/health_triples_with_reasons.csv`.

Expected normalized columns:

- `subject`
- `predicate`
- `object`
- `reason_mechanism`
- `symptoms`

The original CSV may contain rows wrapped inside a single quoted string with embedded commas.

## Normalization

Use `csv_normalizer.normalize_health_triples_csv()` to:

- read UTF-8-SIG source data
- remove leading/trailing quotes
- parse each row into five fields
- preserve embedded commas in `reason_mechanism`/`symptoms`
- write normalized CSV when `output_path` is provided

## CLI testing

Run from the module root:

```powershell
python main.py --subject "魚油"
python main.py --subject "魚油" --object "抗凝血劑"
python main.py --semantic-json "../semantic_extraction/outputs/example.json"
```

## Semantic Extraction integration

The service accepts `extracted_information` from Semantic Extraction and builds knowledge queries from:

- `label_information.active_or_key_ingredients`
- `label_information.ingredients`
- `entities.ingredients`
- `entities.products`

Objects may be drawn from `entities.drugs`, `entities.foods`, and `entities.supplements`.

A normalization helper accepts both standard `extracted_information` and link combined results.

## Research Pipeline integration

The module is designed as an optional stage in `research_pipeline`.

When enabled, it adds `knowledge_retrieval_stage` to the pipeline payload and does not stop the pipeline on failure.

## Adapters

- `LocalCsvAdapter`: reads normalized CSV locally and returns interactions.
- `Neo4jAdapter`: placeholder for future graph database support.

## Notes

- Data is incomplete, and results are partial.
- Not finding an interaction does not mean the substance is safe.
- This is not medical advice and cannot replace a physician or pharmacist judgment.
