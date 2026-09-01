# 呷安心｜NutriSafe AI

基於 Multi-Agent、RAG 與多模態技術之保健食品安全辨識平台

## 系統介紹

「呷安心」是一套以 LINE Official Account 為使用介面的
保健食品安全辨識平台。使用者可透過文字、圖片、語音及網頁連結
查詢保健食品資訊，系統整合官方資料、知識圖譜與人工智慧技術，
提供產品查證、成分分析、搭配風險及可疑廣告警示。

## 主要功能

- 多模態輸入：文字、圖片、語音、網址
- 保健食品產品與登記資料查證
- 成分與功效資訊查詢
- 保健品搭配與交互作用提醒
- 個人化安全設定
- 可疑宣稱與詐騙廣告辨識
- TFDA、Supabase、Neo4j 多來源資料查證

## 系統架構

LINE
→ FastAPI
→ Controller / Researcher / Report Agent
→ OCR / Vision / STT / Link Extraction
→ RAG / Supabase / Neo4j / TFDA
→ LINE Flex Message

## 使用技術

- Python
- FastAPI
- LINE Messaging API
- OpenAI API / Vision
- EasyOCR
- Whisper
- Trafilatura
- Supabase PostgreSQL
- Neo4j AuraDB
- RAG
- Git / GitHub