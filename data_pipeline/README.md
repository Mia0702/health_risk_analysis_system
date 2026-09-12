# Data Pipeline

`data_pipeline` 集中管理資料檔、資料字典、審核狀態，以及提供給資料庫的匯入輸出。此目錄不承擔 production query flow，也不放置研究流程的處理邏輯。

## 資料生命週期

- `raw/` 保存來源資料。來源值不得修改；任何清理或轉換都必須在後續層級進行。
- `staging/` 保存可重新產生的清理與標準化結果。可以清理資料，但每筆記錄都必須保留可追溯至原始資料的 `raw_record_id`。
- `reviews/` 保存審核狀態。`pending/` 中的資料不得進入正式 DB 或知識圖譜（KG）；審核結果分別進入 `approved/` 或 `rejected/`。
- `curated/` 僅保存經人工審核通過的資料，依 products、ingredients、claims、interactions 與 evidence 分類。
- `imports/` 保存供 Supabase 與 Neo4j 使用的匯入輸出，不保存應用程式查詢邏輯。
- `manifests/` 保存資料批次、來源、版本與產物清單。
- `schemas/` 保存資料檔與資料字典的結構定義；此處文件不修改既有 Supabase 或 Neo4j schema。

## 主資料與投影原則

- Supabase 是唯一可信主資料（single source of truth）。
- Neo4j 是由 Supabase 重建的查詢投影。
- Neo4j 不得反向覆蓋 Supabase。
- 未通過人工審核的資料不得寫入正式 Supabase 或 Neo4j。

## 既有 TFDA 產物

`tfda_merge_v3/` 是既有／legacy TFDA 合併產物。本次不移動或修改其中任何 CSV；未來資料只有在定義並執行明確 migration 後，才能移入 `data_pipeline/`。
