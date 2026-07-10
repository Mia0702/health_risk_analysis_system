# Knowledge Retrieval Quick Start

This quick start shows the most common local commands for the Knowledge Retrieval module.

This document may need further review by the project team.

## Interaction Lookup

```powershell
cd knowledge_retrieval
python main.py --subject "fish oil"
python main.py --subject "fish oil" --object "warfarin"
python main.py --subject "fish oil" --debug
```

## Claim Keyword Detection

```powershell
python main.py --detect-claims --text "This product can cure diabetes and is guaranteed effective."
```

## Health Food Product Lookup

```powershell
python main.py --query-product --product-name "魚油"
python main.py --query-product --certificate-no "衛部健食字第A00235號"
python main.py --query-product --company-name "大研生醫"
```

Product results include certificate status and validity:

- `valid`
- `expired`
- `revoked`
- `unknown`

## Optional Neo4j Import

```powershell
python main.py --import-to-neo4j
python main.py --import-food-drug-conflicts-to-neo4j
python main.py --import-health-food-products-to-neo4j
```

Neo4j requires `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE` in `.env`.

## Safety Note

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.
