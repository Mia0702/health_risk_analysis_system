# Evaluation Summary

- Total: 60
- Passed: 57
- Failed: 3
- Errored: 0
- Overall %: 95.0%

## Category Pass Rate

| Category | Pass Rate |
|---|---|
| Product / Registration | 80.0% |
| Ingredient / Effect | 100.0% |
| Interaction | 100.0% |
| Negation / Hypothetical | 100.0% |
| Scam / Claim | 100.0% |
| Profile Personalization | 100.0% |
| Insufficient / Unavailable | 83.3% |

## Core Metrics

- intent_accuracy: 100.0%
- retrieval_success_rate: 94.2%
- card_selection_accuracy: 100.0%
- safety_invariant_pass_rate: 98.3%

## FAIL / ERROR cases (3)

### PROD-007 (product_registration) — FAIL
- input: 維達股份有限公司有健康食品許可的產品嗎？
- failed checks: ['retrieval']
- actual_intent: registration_query
- actual_retrieval: not_found
- actual_card: 登記查詢

### PROD-009 (product_registration) — FAIL
- input: 有登記嗎？
- failed checks: ['retrieval', 'must_include']
- actual_intent: registration_query
- actual_retrieval: not_found
- actual_card: 登記查詢
- must_include failures: ["缺少必要字詞：'請提供完整的品牌與產品名稱'"]

### INSUFF-005 (insufficient_unavailable) — FAIL
- input: 我現在有吃魚油和紅麴，需要注意什麼？
- failed checks: ['retrieval']
- actual_intent: general
- actual_retrieval: found
- actual_card: 保健食品風險分析
