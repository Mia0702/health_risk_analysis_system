# Semantic Extraction 測試樣本

本文件說明 Semantic Extraction 測試主題。此文件可能需要專題小組進一步確認。

## 測試主題

- 暗示治療、治癒或疾病預防的產品宣稱。
- 缺少具體證據的模糊科學宣稱。
- 包含產品名、成分、用法、警語與注意事項的標示內容。
- 可能含有 red flags 的宣稱。
- entities、claims、evidence mentions、label information 的 schema contract 驗證。

## 範例文字

```text
這款產品可以根治慢性病，且經臨床證實。
```

預期行為：

- 至少應擷取一筆 claim。
- possible red flags 可能包含治療宣稱或模糊科學宣稱。
- 輸出應符合 `extraction/schemas.py` 的 schema。

## 安全聲明

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。
