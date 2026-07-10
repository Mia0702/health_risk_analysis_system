# Knowledge Retrieval Completion Summary

This historical summary records the main capabilities implemented in the Knowledge Retrieval module. It may need further review by the project team.

## Current Capabilities

- Local CSV interaction lookup.
- Optional Neo4j adapter and importers.
- Food-drug conflict importer.
- Claim keyword detection with multi-encoding CSV loading.
- Health food product lookup from `health_food_produce.csv`.
- Certificate status validity classification.

## Important Data Files

- `data/health_triples_with_reasons.csv`
- `data/health_triples_normalized.csv`
- `data/food_drug_conflicts.csv`
- `data/claim_keywords.csv`
- `data/health_food_produce.csv`

## Key CLI Commands

```powershell
python main.py --subject "fish oil" --object "warfarin"
python main.py --detect-claims --text "This product can cure diabetes."
python main.py --query-product --product-name "魚油"
python main.py --import-health-food-products-to-neo4j
```

## Testing

```powershell
python -m pytest knowledge_retrieval/tests
```

## Safety Note

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.
