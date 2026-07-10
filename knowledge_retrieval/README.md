# Knowledge Retrieval

Knowledge Retrieval is the local knowledge layer for the Health Risk Analysis System. It supports interaction lookup, suspicious claim keyword detection, and legal health food product lookup. Local CSV is the stable default; Neo4j is optional.

This module is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Module Overview

The module can be used directly through `main.py`, imported by `research_pipeline`, or wrapped as agent tools. It keeps different knowledge tasks separate:

- Interaction lookup for ingredients, foods, supplements, and drugs.
- Claim keyword detection for risky promotional wording.
- Health food product lookup for official product records and certificate status.

## Data Files

- `data/food_drug_conflicts.csv`: direct item-to-contraindication dataset.
- `data/health_triples_normalized.csv`: normalized interaction triples.
- `data/health_triples_with_reasons.csv`: source interaction triples with reasons and symptoms.
- `data/claim_keywords.csv`: suspicious claim keyword list. The loader supports `utf-8-sig`, `utf-8`, `cp950`, and `big5`.
- `data/claim_keywords_utf8.csv`: optional UTF-8-SIG converted copy.
- `data/health_food_produce.csv`: legal health food product records.

## Interaction Lookup

Interaction lookup checks whether extracted subjects such as products or ingredients may conflict with foods, drugs, or supplements.

CLI examples:

```powershell
python main.py --subject "fish oil" --object "warfarin"
python main.py --semantic-json "../semantic_extraction/outputs/example.json"
```

The result includes query terms, interaction results, warnings, adapter metadata, and fallback information when Neo4j is unavailable.

## Claim Keyword Detection

Claim detection scans text for keywords related to disease treatment, disease prevention, guaranteed effects, exaggerated claims, and authority endorsement.

```powershell
python main.py --detect-claims --text "這款產品可以根治糖尿病，保證有效。"
```

The result includes `claim_keyword_status`, matched keywords, risk levels, weights, categories, reasons, and warnings. `not_found` is not proof of safety.

## Health Food Product Query

Health food product lookup reads `health_food_produce.csv` and supports:

- Product name query.
- Certificate number query.
- Company name query.
- Approved effect and claim display.
- Warning and notice display in JSON output.

```powershell
python main.py --query-product --product-name "魚油"
python main.py --query-product --certificate-no "衛部健食字第A00235號"
python main.py --query-product --company-name "大研生醫"
```

## Certificate Status / Validity

Each product result includes:

```json
{
  "certificate_validity": "valid | expired | revoked | unknown",
  "certificate_status_warning": "..."
}
```

Rules:

- `valid`: status contains `核可` and does not contain invalidation terms.
- `expired`: status contains `本證失效`, `失效`, or `逾期`.
- `revoked`: status contains `註銷`, `廢止`, or `撤銷`.
- `unknown`: empty or unrecognized status.

Query results sort `valid` first, then `unknown`, then `expired` and `revoked`.

## Local CSV Adapter

The Local CSV adapter is the default and is designed to work without external services. It is the recommended path for tests, demos, and offline use.

## Optional Neo4j Adapter

Neo4j support is optional. Configure these variables only when using graph import or graph query:

```text
NEO4J_URI=neo4j+s://your-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password_here
NEO4J_DATABASE=neo4j
```

Do not commit real credentials.

## Import to Neo4j

```powershell
python main.py --import-to-neo4j
python main.py --import-food-drug-conflicts-to-neo4j
python main.py --import-health-food-products-to-neo4j
```

Optional clear-and-import:

```powershell
python main.py --import-health-food-products-to-neo4j --clear-existing
```

If Neo4j constraints are unsupported, the importer records warnings and continues when possible.

## CLI Examples

```powershell
python main.py --detect-claims --text "這款產品可以根治糖尿病，保證有效。"
python main.py --query-product --product-name "魚油"
python main.py --query-product --product-name "魚油" --adapter local_csv
python main.py --query-product --product-name "魚油" --adapter neo4j
python main.py --convert-claim-keywords-to-utf8
```

## Output Format

Product query output:

```json
{
  "status": "success",
  "product_query_status": "found",
  "query": {},
  "products": [
    {
      "certificate_no": "...",
      "product_name": "...",
      "company_name": "...",
      "certificate_status": "核可",
      "certificate_validity": "valid",
      "certificate_status_warning": "..."
    }
  ],
  "summary": {
    "total_found": 1,
    "valid_count": 1,
    "expired_count": 0,
    "revoked_count": 0,
    "unknown_count": 0
  },
  "warnings": []
}
```

## Warnings and Safety Notes

- `not_found` does not mean safe, legal, or risk-free.
- A found product record does not mean the product is suitable for every user.
- An expired, revoked, cancelled, or unknown certificate status should not be treated as current approval.
- Interaction and claim keyword results are preliminary screening signals only.
