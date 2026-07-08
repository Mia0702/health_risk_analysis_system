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
- `Neo4jAdapter`: optional graph adapter for Neo4j-backed interaction lookup.

## Notes

- Data is incomplete, and results are partial.
- Not finding an interaction does not mean the substance is safe.
- This is not medical advice and cannot replace a physician or pharmacist judgment.

## Neo4j Adapter v0.1

Neo4j support is optional. Local CSV remains the stable default and fallback, so demos and pipelines can still run when Neo4j is not available.

### 1. 設定 `.env`

Copy the root `.env.example` to `.env`, then set Neo4j credentials:

```text
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_password
NEO4J_DATABASE=neo4j
```

Do not commit real passwords or `.env` files.

### 2. 匯入資料

Run from the module root:

```powershell
cd knowledge_retrieval
python main.py --import-to-neo4j
```

To clear existing graph data before importing:

```powershell
python main.py --import-to-neo4j --clear-existing
```

The importer loads the normalized CSV through `data_loader.load_health_triples()`, creates constraints/indexes when supported, and uses `MERGE` for nodes and relationships.

### 3. 查詢

```powershell
python main.py --subject "魚油" --object "抗凝血劑" --adapter neo4j
```

If Neo4j is unavailable and fallback is enabled, the CLI prints:

```text
Neo4j unavailable. Falling back to Local CSV.
Found: X
```

### 4. Research Pipeline 使用 Neo4j

```powershell
cd research_pipeline
python main.py --type text --text "我每天吃魚油，也有服用抗凝血劑。" --include-knowledge-retrieval --knowledge-adapter neo4j
```

When Neo4j fails, the pipeline continues and `knowledge_retrieval_stage.result.fallback` records the fallback reason.

### 5. Neo4j schema

Nodes:

```cypher
(:Ingredient {
  name: string,
  normalized_name: string
})

(:InteractionTarget {
  name: string,
  normalized_name: string,
  category: "drug" | "food" | "supplement"
})
```

Relationships:

```cypher
(:Ingredient)-[:CONTRAINDICATED_WITH {
  predicate: string,
  interaction_category: string,
  reason_mechanism: string,
  symptoms: string,
  severity: string,
  source: string
}]->(:InteractionTarget)
```

Predicate mapping:

- `Contraindication_Drug` -> `drug`
- `Contraindication_Food` -> `food`
- `Contraindication_Supplement` -> `supplement`

Constraints/indexes:

```cypher
CREATE CONSTRAINT ingredient_name IF NOT EXISTS
FOR (i:Ingredient)
REQUIRE i.normalized_name IS UNIQUE

CREATE CONSTRAINT interaction_target_name IF NOT EXISTS
FOR (t:InteractionTarget)
REQUIRE (t.normalized_name, t.category) IS UNIQUE
```

If the Neo4j version does not support the composite constraint, the importer records the constraint error and attempts a fallback index without aborting the whole import.

### 6. Fallback 到 Local CSV

`retrieve_health_interactions(..., adapter_name="neo4j", fallback_to_local_csv=True)` catches missing password, missing package, connection failures, and query failures. It returns `status: success` when Local CSV fallback succeeds and includes:

```json
{
  "fallback": {
    "used": true,
    "from": "neo4j",
    "to": "local_csv",
    "reason": "..."
  }
}
```

### 7. 注意事項

- Neo4j is optional and should not be required for demo-day LINE flows.
- `NEO4J_PASSWORD` is checked only when using the Neo4j adapter or importer.
- Query matching shares `matching_utils.normalize_term()`, aliases, exact, alias, and partial matching with Local CSV.

## 匯入食藥衝突資料到 Neo4j AuraDB

This importer loads `knowledge_retrieval/data/food_drug_conflicts.csv` into a minimal AuraDB graph for direct item-to-contraindication lookup.

### 1. 放置 CSV

```text
knowledge_retrieval/data/food_drug_conflicts.csv
```

Expected columns:

- `品項 (Item)`
- `禁忌對象/交互作用 (Contraindication)`
- `詳細機轉與說明 (Description)`
- `文獻來源網址 (Source URL)`

### 2. 設定根目錄 `.env`

```text
NEO4J_URI=neo4j+s://your-aura-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password_here
NEO4J_DATABASE=neo4j
```

### 3. 安裝套件

```powershell
pip install neo4j
```

### 4. 匯入

```powershell
cd knowledge_retrieval
python main.py --import-food-drug-conflicts-to-neo4j
```

Optional clear-and-import:

```powershell
python main.py --import-food-drug-conflicts-to-neo4j --clear-existing
```

The importer returns:

```json
{
  "status": "success",
  "rows_processed": 264,
  "items_merged": 264,
  "targets_merged": 264,
  "relationships_merged": 264,
  "sources_merged": 264,
  "errors": []
}
```

### 5. 查詢

```powershell
python main.py --subject "魚油" --object "抗凝血劑" --adapter neo4j
```

Without `--object`, Neo4j returns all contraindication targets for the subject:

```powershell
python main.py --subject "魚油" --adapter neo4j
```

### AuraDB Schema

Nodes:

```cypher
(:HealthItem {
  name: string,
  normalized_name: string
})

(:ContraindicationTarget {
  name: string,
  normalized_name: string
})

(:Source {
  url: string
})
```

Relationships:

```cypher
(:HealthItem)-[:HAS_CONTRAINDICATION {
  description: string,
  severity: string,
  source_url: string,
  source_dataset: "food_drug_conflicts_csv"
}]->(:ContraindicationTarget)

(:HealthItem)-[:SUPPORTED_BY]->(:Source)
```

Constraints:

```cypher
CREATE CONSTRAINT health_item_normalized_name IF NOT EXISTS
FOR (n:HealthItem)
REQUIRE n.normalized_name IS UNIQUE

CREATE CONSTRAINT contraindication_target_normalized_name IF NOT EXISTS
FOR (n:ContraindicationTarget)
REQUIRE n.normalized_name IS UNIQUE

CREATE CONSTRAINT source_url IF NOT EXISTS
FOR (n:Source)
REQUIRE n.url IS UNIQUE
```

If a constraint statement is not supported by the Neo4j/AuraDB version, the importer records a warning in `errors` and continues importing.
