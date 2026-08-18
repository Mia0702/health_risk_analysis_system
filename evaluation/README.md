# Golden Evaluation Framework（Professor Release Evaluation Phase 1）

量化 8/22 前版本可靠性用的 Golden Test Dataset 與可重複執行的 evaluation
runner。**不是新功能**，只讀取現有 production 函式的輸出並做語意層級斷言。

## 檔案

- `golden_cases.csv`：60 題 Golden Dataset（見下方欄位說明）。
- `run_golden_eval.py`：evaluation runner，直接呼叫正式系統函式：
  - `intent_classifier.classify_intent()`
  - `researcher_agent.analyze_user_text_or_link()`（真實 GPT + 真實 Neo4j）
  - `main._build_outgoing_message()`（含所有 `_attach_*` 前置查詢與
    `REPORT_BUILDERS` 卡片派發）
  - `profile_context.build_user_profile_context()`（Profile fixture 注入，
    不寫入 production Supabase）
- `results/latest.json` / `results/latest.md`：每次執行覆蓋的最新結果。

## 執行方式

```
python evaluation/run_golden_eval.py
python evaluation/run_golden_eval.py --category interaction
python evaluation/run_golden_eval.py --test-id INT-001
```

`--category` 可選值：`product_registration`／`ingredient_effect`／
`interaction`／`negation_hypothetical`／`scam_claim`／`profile`／
`insufficient_unavailable`。

## CSV 欄位

| 欄位 | 說明 |
|---|---|
| `test_id` | 案例編號，依 category 前綴（PROD/EFF/INT/NEG/SCAM/PROF/INSUFF）|
| `category` | 對應本輪 7 大分類之一 |
| `input_type` | 目前皆為 `text`（本輪只做文字輸入的 evaluation）|
| `input_text` | 真實送進 `analyze_user_text_or_link()` 的原始文字 |
| `expected_intent` | 預期 `classify_intent()` 結果 |
| `expected_entities_json` | 預期語意萃取 entities 的**寬鬆**期待值（互為子字串即算符合，不要求完全相同字串）|
| `expected_retrieval` | 依 category 而定的「retrieval 層語意狀態」，見下方對照表 |
| `expected_card_type` | 預期卡片（`_build_outgoing_message()` 回傳的 alt_text，或 `text`/`disambiguation`）|
| `must_include` | 用 `;` 分隔的必要字詞／概念清單（AND，全部都要出現在輸出文字中）|
| `must_not_include` | 用 `;` 分隔的禁止字詞清單（AND，全部都不可以出現）|
| `profile_fixture_json` | 若非空，代表這題要注入的 Profile fixture（原始 profile row 格式，交給 `build_user_profile_context()` 轉換，**不觸碰 production Supabase**）|
| `data_dependency` | 這筆期待值的依據（`production_neo4j:...`／`local_health_interaction_csv:...`／`none`／`injected fixture`／`[SIMULATE_UNAVAILABLE]` 特殊標記）|
| `notes` | 補充說明 |

### `expected_retrieval` 依 category 的對照

- `product_registration`：`product_retrieval_stage.status`（found／not_found／skipped）
- `ingredient_effect`：`ingredient_effect_retrieval_stage.status`（found／not_found／unavailable）
- `interaction` / `negation_hypothetical` / `profile`：`knowledge_retrieval_stage.result.interaction_context_status`（pair_query／confirmed_co_use／product_only／uncertain）
- `scam_claim`：`scam_signal_true` / `scam_signal_false`（對應 `is_scam_signal`）
- `insufficient_unavailable`：依實際觸發的 stage 動態選擇（見 `run_golden_eval.py::_extract_actual_retrieval`）

空白代表這題不檢查 retrieval 狀態（例如探索性、跨案例已由其他題目覆蓋語意狀態的案例）。

## `[SIMULATE_UNAVAILABLE]`

Neo4j unavailable 無法在「真實已連線」的正式環境中自然觸發，因此 runner
對 `data_dependency` 含有 `[SIMULATE_UNAVAILABLE]` 標記的題目，會在呼叫
`_build_outgoing_message()` 前暫時把 `main.run_ingredient_effect_retrieval`
替換成一個會拋出 `ConnectionError` 的假函式，藉此讓
`_attach_ingredient_effect_retrieval()` 真正的 except／graceful degradation
分支被執行到；語意萃取、intent 分類、卡片組裝全部仍是正式流程，只有最底層
的 Neo4j 連線這一步被模擬中斷。呼叫結束後立刻還原，不影響後續題目。

## 不是什麼

- 不是 production Neo4j／Supabase 的 integration test 替代品。
- 不是把 mock 稱為「真實 integration」——見完成報告對 A/B/C 三種驗證方式的區分。
- 不會為了讓題目 PASS 而修改 production business logic；FAIL 只會被記錄，
  是否修改由後續輪次決定。
