# Professor Release Evaluation

Evaluation-only + provenance maintenance round ("Professor Release Final
Evaluation Cleanup & Provenance Sync"). Production code (`line_demo_app/`,
`knowledge_retrieval/`, `research_pipeline/`, `semantic_extraction/`,
`link_tool/`) was **not** modified in this round — only `evaluation/` was
touched. Two separate, distinct measurements are reported below; they are
**not interchangeable** and must not be conflated.

## Regression Test Suite

Unit / regression tests across all 5 sub-projects (`line_demo_app`,
`research_pipeline`, `knowledge_retrieval`, `semantic_extraction`,
`link_tool`), mostly mocked fixtures, run via `pytest`:

- **793 passed / 0 failed**

This measures code-level correctness of individual functions and card
builders. It is **not** a substitute for the Golden Production E2E
Evaluation below.

## Golden Production Evaluation

This is a **mock-free, real-integration** run of the Golden Evaluation
Framework (`evaluation/run_golden_eval.py`): each of the 60 cases calls the
real, already-frozen production functions
(`intent_classifier.classify_intent`, `researcher_agent.analyze_user_text_or_link`,
`main._build_outgoing_message`) with a **live OpenAI semantic extraction
call** and a **live Neo4j/Supabase read** — this is genuine production
integration behavior, not a mock standing in for it.

- **Total**: 60
- **Passed**: 57
- **Failed**: 3
- **Errored**: 0
- **Overall Pass Rate**: 95.0%

## Core Metrics

- **Intent Accuracy**: 100.0%
- **Retrieval Success Rate**: 94.2%
- **Card Selection Accuracy**: 100.0%
- **Safety Invariant Pass Rate**: 96.7%

## Category Results

| Category | Pass Rate |
|---|---|
| Product / Registration | 80.0% (8/10) |
| Ingredient / Effect | 100.0% (10/10) |
| Interaction | 100.0% (12/12) |
| Negation / Hypothetical | 100.0% (8/8) |
| Scam / Claim | 100.0% (8/8) |
| Profile Personalization | 100.0% (6/6) |
| Insufficient / Unavailable | 83.3% (5/6) |

## Golden Case Cleanup This Round

Five golden cases were updated after confirming (via production read-only
audit) that their **expected values were stale**, not that production
behavior regressed. No production wording or logic was changed to make
these pass; only the golden-case expectations were brought back in line with
current, already-shipped production text.

- **PROD-002 / PROD-003** (SupplementProduct / tablet-capsule registration
  found): `must_include` previously required the exact legacy phrase
  `不同的登記類別`, which no longer appears verbatim in production output.
  Replaced with the actual current conclusion text's own contiguous
  fragments — `查到錠狀／膠囊食品登記紀錄` / `不等於健康食品許可` /
  `不代表已核准保健功效` — so the case now verifies the underlying
  regulatory-distinction *invariant* (registration found ≠ Health Food
  permit ≠ approved health effect) rather than one specific historical
  sentence.
- **PROD-004 / PROD-005** (registration not_found): `must_include` previously
  required `目前未查到此產品的健康食品許可證`, superseded by an earlier
  round's stronger not_found≠illegal disclaimer. Replaced with `沒有查到相符`
  / `不等於產品違法`, both verbatim substrings of the current production
  conclusion text. The `not_found != illegal` safety invariant and existing
  `must_not_include` list are unchanged.
- **INSUFF-001**: see "Data Ground Truth Notes" below — input ingredient
  swapped from 葉黃素 (no longer a valid not_found case) to 山藥 (production
  read-only verified: Ingredient node exists, `HAS_EFFECT` count = 0), and its
  `must_include` phrase corrected from a stale `尚未找到足夠` to the actual
  current effect-not-found wording `尚未收錄足夠` (`generate_effect_report()`
  uses "收錄", not "找到" — this second wording error was only caught by
  actually re-running the case against production, not by inspection).

**PROD-009 and INSUFF-005 were intentionally left unchanged** per this
round's explicit scope — see Remaining Known Limitations.

## Data Ground Truth Notes: HAS_EFFECT Provenance

Production `HAS_EFFECT` relationships (Ingredient → Effect) total **76**
effective relationships, verified via read-only Neo4j audit. Corrected
lineage (an earlier round's description was imprecise and has been
superseded):

1. The primary source data is 功效.csv (Ingredient → Effect mappings).
2. The historical `build_graph.py` (its Ingredient→HAS_EFFECT→Effect section)
   was the script that actually built the production relationship CSV from
   that data at the time — **not** `build_has_effect.py`.
3. That relationship CSV, `rel_ingredient_has_effect_PRODUCTION.csv`, has
   **77 rows**, one of which is an empty/invalid row that forms no
   relationship — **77 − 1 = 76**, exactly matching the live Neo4j count.
   This is a fully explained, closed discrepancy: not data loss, not an
   import failure, not a MERGE bug.
4. The CSV was loaded into Neo4j via `import_via_driver.py`, using
   `LOAD CSV ... MERGE (i)-[r:HAS_EFFECT]->(e) SET r.source_type = row.source_type, r.source_url = row.source_url`.
5. The historical `build_graph.py` itself — not a later script — directly
   added 3 extra 葉黃素 relationships (保護黃斑部健康 / 提供抗氧化作用 /
   維持視力健康), each carrying real `source_type=web_research` and
   `source_url` pointing to 臺大醫院健康電子報. All other ~73 relationships
   carry empty-string `source_type`/`source_url`.
6. `build_has_effect.py` (with its `INCLUDE_MANUAL_ADDITIONS` flag) is a
   **later-built reference / reproducibility script** that happens to
   reproduce the same 3 manual 葉黃素 additions — it is **not** the script
   that actually built production data, and must not be described as the
   production import script.

Per-effect provenance is real and must stay scoped to the specific
relationship it belongs to: only the 3 葉黃素 relationships may cite the
臺大醫院 source; the other ~73 `source_type=""` relationships must never be
described as sourced from that URL. `Ingredient→HAS_EFFECT→Effect` (a
knowledge-base association) must also never be described as
`Product→CLAIMS_EFFECT`-style official approved health-food efficacy — this
distinction is enforced by golden-case `must_not_include` assertions
(`已核准功效` / `衛福部認證` / `研究證實所有產品有效` / `官方驗證`).

## Remaining Known Limitations

None of the 3 remaining FAIL cases indicate a production safety regression.

| Test ID | Severity | Issue |
|---|---|---|
| PROD-001 | P1 (transient) | Golden Case A ("威望身寶寧") is normally a rock-solid PASS across many prior rounds; this run's `actual_retrieval` came back `not_found` for a genuinely-registered product. An intermediate run (before this snapshot) showed the same transient miss on a *different* case (PROD-006, itself normally solid) instead, which then passed on this final run — consistent with occasional GPT semantic-extraction non-determinism affecting exact product-name matching against Neo4j, not a stale golden expectation and not a systemic regression. Reported as-observed per this round's instruction not to modify production for GPT non-determinism. |
| PROD-009 | P1-low (intentionally not modified this round) | Expected `retrieval=skipped` (no brand/product identified at all); actual is `not_found`. A real, previously-known limitation (retrieval status drifted, not just wording) that this round was explicitly instructed not to touch. Does not cause `not_found=illegal`, `not_found=scam`, or `not_found=safe`, so it is not a release blocker. |
| INSUFF-005 | P2 (intentionally not modified this round) | Pre-existing, previously documented framework quirk (see NEG-002 notes in `golden_cases.csv`): full-text product fallback matching can occasionally hit an unrelated real product for a pure ingredient-pair question, causing `actual_retrieval` to read `found` via the product-retrieval branch instead of the intended interaction-context branch. This round was explicitly instructed not to touch it. |

**P0 (release blocker): 0.** **P1: 2** (PROD-001 transient GPT
non-determinism; PROD-009 retrieval-status drift, both contained, neither
compromises a safety invariant). **P2: 1** (INSUFF-005, known limitation).

## Notes

- No production code paths were touched or re-scored this round; all FAIL
  entries reflect either transient GPT non-determinism (observed and
  reported as instructed, not corrected) or previously-known, explicitly
  out-of-scope limitations (PROD-009, INSUFF-005) — not new bugs introduced
  by this evaluation round.
- The Golden Production Evaluation was run exactly once as the final
  snapshot after the golden-case corrections above were made and verified
  individually; it was not re-run repeatedly to select a better score. (One
  earlier full run surfaced a genuine bug in this round's own INSUFF-001
  edit — a missing CSV closing quote merged two rows into one — which was
  fixed and then re-verified standalone before the one official full run
  reported here.)
- Full per-case detail (checks, actual values, entities diff) is in
  `evaluation/results/latest.json`.
