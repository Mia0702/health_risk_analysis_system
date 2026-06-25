#!/usr/bin/env python
"""Test CSV normalization and query matching"""

from src.csv_normalizer import normalize_health_triples_csv
from src.adapters.local_csv_adapter import LocalCsvAdapter

# Normalize CSV
print("=" * 60)
print("NORMALIZING CSV...")
print("=" * 60)
rows = normalize_health_triples_csv(output_path='data/health_triples_normalized.csv')
print(f"✓ Normalized {len(rows)} rows")

if rows:
    print(f"\nFirst row sample:")
    r = rows[0]
    print(f"  Subject: {repr(r['subject'])}")
    print(f"  Object: {repr(r['object'])}")
    print(f"  Reason: {repr(r['reason_mechanism'][:50])}")

fish_oil = [r for r in rows if r['subject'] == '魚油']
print(f"\n✓ Found {len(fish_oil)} rows with subject='魚油'")

anti_coag = [r for r in rows if '抗凝' in r['object']]
print(f"✓ Found {len(anti_coag)} rows with '抗凝' in object")

# Test adapter matching
print("\n" + "=" * 60)
print("TESTING ADAPTER MATCHING...")
print("=" * 60)

adapter = LocalCsvAdapter()
results = adapter.find_interactions(
    subjects=['魚油'],
    objects=['抗凝血劑'],
    debug=True
)

print(f"\nMatches found: {len(results)}")
for i, match in enumerate(results[:3]):
    print(f"\n{i+1}. {match['subject']} → {match['object']}")
    print(f"   Category: {match['interaction_category']}")
    print(f"   Match type: {match['match_type']}")
    print(f"   Reason: {match['reason_mechanism'][:60]}")
