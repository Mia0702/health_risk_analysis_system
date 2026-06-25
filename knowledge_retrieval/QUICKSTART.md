# Knowledge Retrieval Module - Quick Start

## Overview

The knowledge_retrieval module provides health interaction lookup capabilities, matching queries against a CSV dataset of health product interactions with drugs, foods, and supplements.

## Features

✨ **Smart Query Matching**
- Exact matching for precise queries
- Alias-based matching (e.g., "omega-3" matches "魚油")
- Partial matching for flexible search
- Case-insensitive matching

📊 **Rich Output**
- Interaction severity classification (high/medium/low)
- Reason mechanism and symptom information
- Match type reporting (exact/alias/partial)
- JSON and text output formats

🐛 **Debug Support**
- `--debug` flag for query diagnostics
- Dataset statistics
- Match count details

## Quick Start

### Basic Queries

```bash
# Query for a single health product
python main.py --subject "魚油"

# Query for specific interaction
python main.py --subject "魚油" --object "抗凝血劑"

# Enable debug output
python main.py --subject "魚油" --debug
```

### Expected Output

```
Query:
{'subjects': ['魚油'], 'objects': [], 'predicates': [...]}
Found: 12
- 魚油 vs 抗凝血劑 [Contraindication_Drug | medium] 可能影響凝血效果
- 魚油 vs NSAIDs [Contraindication_Drug | high] 此藥會減弱胃粘膜保護功能
...
JSON output: outputs/20260618_115026_knowledge_retrieval_result.json
```

## Integration with Python

```python
from src.knowledge_retrieval_service import retrieve_health_interactions

result = retrieve_health_interactions(
    extracted_information={
        "entities": {
            "products": ["魚油"],
            "ingredients": ["omega-3"]
        },
        "label_information": {
            "active_or_key_ingredients": ["魚油"]
        }
    },
    adapter_name="local_csv",
    save_outputs=True,
    debug=False
)

print(f"Found: {len(result['interaction_results'])} interactions")
for interaction in result['interaction_results']:
    print(f"- {interaction['subject']} vs {interaction['object']}")
    print(f"  Severity: {interaction['severity']}")
    print(f"  Reason: {interaction['reason_mechanism']}")
```

## Configuration

### Entity Aliases

Add or modify aliases in `config/entity_aliases.py`:

```python
ENTITY_ALIASES = {
    "魚油": ["魚油", "深海魚油", "omega-3", "omega 3"],
    "抗凝血劑": ["抗凝血劑", "抗凝血藥", "華法林"],
    # ... more aliases
}
```

### Settings

Modify behavior in `config/settings.py`:

```python
SOURCE_CSV_PATH = Path(__file__).parent.parent / "data" / "health_triples_with_reasons.csv"
NORMALIZED_CSV_PATH = Path(__file__).parent.parent / "data" / "health_triples_normalized.csv"
DEFAULT_MAX_RESULTS = 20
SUPPORTED_PREDICATES = [
    "Contraindication_Drug",
    "Contraindication_Food", 
    "Contraindication_Supplement"
]
```

## Testing

Run the comprehensive test suite:

```bash
python tests/test_integration.py
```

Tests cover:
- ✅ Exact matching
- ✅ Alias-based matching  
- ✅ Case-insensitive matching
- ✅ Combined queries
- ✅ Semantic input processing
- ✅ Severity classification

## Data Structure

### CSV Format

Source data: `data/health_triples_with_reasons.csv`

```
"Subject,Predicate,Object,Reason_Mechanism,Symptoms",
"魚油,Contraindication_Drug,抗凝血劑,可能影響凝血效果,",
"魚油,Contraindication_Drug,NSAIDs,此藥會減弱胃粘膜保護功能,增加腸胃道出血風險"
...
```

### JSON Output

```json
{
  "status": "success",
  "knowledge_status": "partial",
  "interaction_results": [
    {
      "subject": "魚油",
      "object": "抗凝血劑",
      "predicate": "Contraindication_Drug",
      "interaction_category": "drug",
      "reason_mechanism": "可能影響凝血效果",
      "symptoms": "",
      "match_type": "exact",
      "severity": "medium",
      "source": "local_health_interaction_csv"
    }
  ],
  "summary": {
    "total_found": 1,
    "high_count": 0,
    "medium_count": 1,
    "low_count": 0
  }
}
```

## Command-Line Interface

```
usage: main.py [-h] [--subject SUBJECT] [--object OBJECT] 
               [--semantic-json SEMANTIC_JSON] [--debug]

Knowledge Retrieval CLI

optional arguments:
  -h, --help            show this help message and exit
  --subject SUBJECT     Subject to query
  --object OBJECT       Object to query
  --semantic-json PATH  Path to Semantic Extraction JSON file
  --debug               Enable debug output
```

## Common Use Cases

### Find Drug Interactions
```bash
python main.py --subject "魚油" --object "華法林"
```

### Find Food Interactions
```bash
python main.py --subject "紅麴" --object "葡萄"
```

### Check All Interactions for Product
```bash
python main.py --subject "魚油"
```

### Use Alias (Case-Insensitive)
```bash
python main.py --subject "omega-3"  # Matches 魚油
python main.py --subject "warfarin" # Matches 華法林
```

## Troubleshooting

### No Results Found

1. **Check exact term**: Use correct Chinese characters
2. **Try aliases**: Use `--subject "omega-3"` instead of `--subject "fish oil"`
3. **Enable debug**: Use `--debug` to see query normalization
4. **Verify data**: Check if data exists in `data/health_triples_normalized.csv`

### Debug Output Interpretation

```
[DEBUG] Subjects: ['魚油']
[DEBUG] Objects: ['抗凝血劑']
[DEBUG] Total dataset rows: 291
[DEBUG] Rows matching subject: 12
[DEBUG] Final matches: 1
```

- **Total dataset rows**: How many records are in the knowledge base
- **Rows matching subject**: How many records have the queried subject
- **Final matches**: After applying object/predicate filters

## Performance

- **Dataset**: 291 interactions
- **Query time**: < 1 second
- **Max results**: Configurable (default 20)
- **Memory**: ~5MB for entire dataset

## Support

For issues or questions:
1. Check COMPLETION_SUMMARY.md for technical details
2. Review test cases in tests/test_integration.py
3. Enable --debug for diagnostic output
4. Check logs for error messages

---

**Status**: Production Ready ✅
