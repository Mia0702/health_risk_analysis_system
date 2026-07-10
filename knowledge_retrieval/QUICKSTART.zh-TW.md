# Knowledge Retrieval 快速開始

本文件列出 Knowledge Retrieval 模組最常用的本地指令。

此文件可能需要專題小組進一步確認。

## 交互作用查詢

```powershell
cd knowledge_retrieval
python main.py --subject "fish oil"
python main.py --subject "fish oil" --object "warfarin"
python main.py --subject "fish oil" --debug
```

## 可疑宣稱關鍵詞偵測

```powershell
python main.py --detect-claims --text "這款產品可以根治糖尿病，保證有效。"
```

## 保健食品產品查詢

```powershell
python main.py --query-product --product-name "魚油"
python main.py --query-product --certificate-no "衛部健食字第A00235號"
python main.py --query-product --company-name "大研生醫"
```

產品查詢結果包含證況有效性：

- `valid`
- `expired`
- `revoked`
- `unknown`

## 選用 Neo4j 匯入

```powershell
python main.py --import-to-neo4j
python main.py --import-food-drug-conflicts-to-neo4j
python main.py --import-health-food-products-to-neo4j
```

Neo4j 需要在 `.env` 設定 `NEO4J_URI`、`NEO4J_USERNAME`、`NEO4J_PASSWORD`、`NEO4J_DATABASE`。

## 安全聲明

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。
