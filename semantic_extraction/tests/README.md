# Test Samples

此資料夾目前提供語意抽取的人工驗證樣例。由於核心功能需要呼叫 OpenAI API，建議先用 CLI 驗證下列文本。

## 測試案例一

文字：

```text
吃這個新研發的維生素 V666 可以多活 10 年。
```

期望：

- `entities.products` 可能包含 `維生素 V666`
- `claims` 至少 1 筆
- `claim_category` 接近 `life_extension`
- `possible_red_flags` 應包含 `life_extension_claim`

## 測試案例二

文字：

```text
研究指出，這款保健食品可以根治糖尿病。
```

期望：

- `claims` 至少 1 筆
- `evidence_mentions` 至少 1 筆
- `evidence_mentions[0].is_specific = false`
- `possible_red_flags` 含 `medical_treatment_claim` 或 `vague_scientific_claim`

## 測試案例三

文字：

```text
金盞花葉黃素複方咀嚼錠
成份：葉黃素、維生素C、維生素E
食用方法：每日3粒
注意事項：請勿超過建議攝取量
```

期望：

- `label_information.product_name` 有值
- `label_information.ingredients` 有值
- `label_information.usage` 有值
- `label_information.warnings` 有值
