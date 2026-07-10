# 專案結構

本文件摘要說明 `health_risk_analysis_system` 的 Repository 結構。

此文件可能需要專題小組進一步確認。

## 頂層結構

```text
health_risk_analysis_system/
├── text_tool/              # 文字驗證與清理
├── image_tool/             # 圖片分析與 OCR/Vision 流程
├── speech_tool/            # 語音轉文字與文字清理
├── link_tool/              # URL 擷取、文章抽取與嵌入圖片候選
├── semantic_extraction/    # 結構化語意擷取
├── knowledge_retrieval/    # CSV 與選用 Neo4j 知識查詢
├── research_pipeline/      # 整合 pipeline
├── line_demo_app/          # LINE Webhook Demo 與 Flex Card 報告
├── docs/                   # 專案文件
├── scripts/                # 工具腳本
├── requirements.txt
└── README.md
```

## 資料與輸出

- 來源 CSV 位於各模組的 `data/` 目錄。
- 產生的檔案位於 `outputs/`，不應提交。
- 本機秘密資訊應放在 `.env`，且不可提交。

## 安全聲明

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。
