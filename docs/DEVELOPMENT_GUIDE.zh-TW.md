# 開發指南

本文件說明基本本地開發流程。

此文件可能需要專題小組進一步確認。

## 環境設定

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

請在 `.env` 設定本機秘密資訊，且不要提交 `.env`。

## 常用指令

```powershell
python research_pipeline/main.py --type text --text "這款產品可以根治糖尿病。" --include-claim-detection
python knowledge_retrieval/main.py --detect-claims --text "這款產品可以根治糖尿病。"
python knowledge_retrieval/main.py --query-product --product-name "魚油"
python line_demo_app/local_test.py --text "這款產品可以根治糖尿病。"
```

## 測試

修改模組時請執行對應測試：

```powershell
python -m pytest knowledge_retrieval/tests
python -m pytest line_demo_app/tests
python -m pytest research_pipeline/tests
```

## 開發規則

- 不要提交 `.env`、API key、LINE token、Neo4j 密碼、cache 或 outputs。
- 保持模組邊界清楚。
- 行為改動應補上聚焦測試。
- Neo4j 應維持選用；Local CSV 必須可用。
- 不可把 `not_found` 描述成安全。

## 安全聲明

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。
