# Knowledge Retrieval 完成摘要

本歷史摘要記錄 Knowledge Retrieval 模組目前的主要能力。此文件可能需要專題小組進一步確認。

## 目前能力

- Local CSV 交互作用查詢。
- 選用 Neo4j adapter 與匯入工具。
- Food-drug conflict 匯入工具。
- 支援多種編碼 CSV 的可疑宣稱關鍵詞偵測。
- 依 `health_food_produce.csv` 查詢保健食品產品資料。
- 證況有效性分類。

## 重要資料檔

- `data/health_triples_with_reasons.csv`
- `data/health_triples_normalized.csv`
- `data/food_drug_conflicts.csv`
- `data/claim_keywords.csv`
- `data/health_food_produce.csv`

## 主要 CLI 指令

```powershell
python main.py --subject "fish oil" --object "warfarin"
python main.py --detect-claims --text "這款產品可以根治糖尿病。"
python main.py --query-product --product-name "魚油"
python main.py --import-health-food-products-to-neo4j
```

## 測試

```powershell
python -m pytest knowledge_retrieval/tests
```

## 安全聲明

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。
