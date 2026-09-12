# 呷安心 PGVector RAG 小型測試文件包

## 放置位置

將整個 `rag_smoke_test_2026-09-11` 資料夾複製到專案的：

`data_pipeline/raw/literature/rag_smoke_test_2026-09-11/`

第一次測試只索引本資料夾中的 5 個 `.txt`，不要把 `README_TEST.md` 與
`manifest.json` 一起送入向量索引。

## 文件角色

1. `01_TW_health_food_definition.txt`：台灣健康食品法律定義。
2. `02_TW_health_food_license_validity.txt`：許可證與有效期限。
3. `03_PUBMED_31422671_omega3_triglycerides.txt`：魚油／Omega-3 功效證據摘要。
4. `04_PUBMED_10838651_calcium_levothyroxine.txt`：鈣與左旋甲狀腺素交互作用摘要。
5. `05_SYNTHETIC_product_label_ocr.txt`：虛構產品標示 OCR 測試，不得當成真實產品資料。

## 測試原則

- 此包是 smoke test，不是正式知識庫。
- 正式回答應顯示來源、PMID／DOI、資料狀態與擷取日期。
- 虛構標示只能測試產品名稱、成分與警語檢索，不能成為醫療或法規證據。
- PubMed 文件為自行整理摘要，不是論文全文。
- 首次索引建議使用 `status=approved`、`visibility=private`、`country_code=TW/US`。

## 建議測試問題與預期命中

| 問題 | 預期文件 |
|---|---|
| 法律上的健康食品是什麼？ | 01 |
| 健康食品許可證有效期限多久？ | 02 |
| Omega-3 對三酸甘油酯有什麼證據？ | 03 |
| 鈣會不會影響甲狀腺藥物？ | 04 |
| 安心鈣+D3錠含有哪些成分？ | 05 |

## 執行順序

1. 在新 Git repository 根目錄執行 `python scripts/index_rag_documents.py --help`。
2. 先依 CLI 實際參數執行 dry-run，確認只找到 5 個 `.txt`。
3. 確認輸出不含 API key、service role key 或完整 `.env`。
4. Supabase migration 尚未套用時，不要執行正式寫入。
5. migration、RLS 與 RPC 驗證完成後，再正式索引這 5 份文件。
6. 分別查詢上表 5 題，記錄 top-k、similarity、命中文件與來源網址。
7. 測試一題不存在於文件包的問題，確認系統會回答「資料不足」，而非自行編造。
