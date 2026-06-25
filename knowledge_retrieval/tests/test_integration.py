"""Comprehensive test suite for knowledge retrieval module."""

import json
import sys
from pathlib import Path

# Add parent directory to path so we can import src
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.local_csv_adapter import LocalCsvAdapter
from src.knowledge_retrieval_service import retrieve_health_interactions

class TestKnowledgeRetrieval:
    """Test suite for knowledge retrieval functionality."""
    
    def __init__(self):
        self.adapter = LocalCsvAdapter()
        self.passed = 0
        self.failed = 0
        self.results = []
    
    def assert_equal(self, actual, expected, msg):
        """Assert that actual equals expected."""
        if actual == expected:
            print(f"[PASS] {msg}")
            self.passed += 1
            return True
        else:
            print(f"[FAIL] {msg} (expected {expected}, got {actual})")
            self.failed += 1
            return False
    
    def assert_greater_equal(self, actual, expected, msg):
        """Assert that actual >= expected."""
        if actual >= expected:
            print(f"[PASS] {msg}")
            self.passed += 1
            return True
        else:
            print(f"[FAIL] {msg} (expected >= {expected}, got {actual})")
            self.failed += 1
            return False
    
    def test_exact_match_fish_oil(self):
        """Test exact match for '魚油' subject."""
        print("\n[TEST 1] Exact match for '魚油'")
        results = self.adapter.find_interactions(
            subjects=['魚油'],
            max_results=20
        )
        self.assert_greater_equal(len(results), 1, f"Found {len(results)} results for '魚油'")
        if results:
            self.assert_equal(results[0]['subject'], '魚油', "First result subject is '魚油'")
            self.assert_equal(results[0]['match_type'], 'exact', "Match type is 'exact'")
    
    def test_alias_match_deep_sea_fish_oil(self):
        """Test alias match for '深海魚油' (alias of '魚油')."""
        print("\n[TEST 2] Alias match for '深海魚油'")
        results = self.adapter.find_interactions(
            subjects=['深海魚油'],
            max_results=20
        )
        self.assert_greater_equal(len(results), 1, f"Found {len(results)} results for '深海魚油'")
        if results:
            self.assert_equal(results[0]['subject'], '魚油', "Matched subject is '魚油'")
    
    def test_alias_match_omega3(self):
        """Test alias match for 'omega-3' (alias of '魚油')."""
        print("\n[TEST 3] Alias match for 'omega-3'")
        results = self.adapter.find_interactions(
            subjects=['omega-3'],
            max_results=20
        )
        self.assert_greater_equal(len(results), 1, f"Found {len(results)} results for 'omega-3'")
        if results:
            self.assert_equal(results[0]['subject'], '魚油', "Matched subject is '魚油'")
    
    def test_case_insensitive_warfarin(self):
        """Test case-insensitive match for 'Warfarin' vs 'warfarin'."""
        print("\n[TEST 4] Case-insensitive match for 'Warfarin'")
        results = self.adapter.find_interactions(
            subjects=['Warfarin'],
            max_results=20
        )
        # Should match via alias lookup (warfarin is alias of 華法林)
        # But we might not have 華法林 in subjects, so this tests alias handling
        print(f"  Found {len(results)} results for 'Warfarin' (may be 0 if 華法林 not in data)")
    
    def test_fish_oil_with_anticoagulant(self):
        """Test query for '魚油' vs '抗凝血劑'."""
        print("\n[TEST 5] Query for '魚油' vs '抗凝血劑'")
        results = self.adapter.find_interactions(
            subjects=['魚油'],
            objects=['抗凝血劑'],
            max_results=20
        )
        self.assert_greater_equal(len(results), 1, f"Found {len(results)} results for '魚油' vs '抗凝血劑'")
        if results:
            self.assert_equal(results[0]['interaction_category'], 'drug', "Interaction category is 'drug'")
    
    def test_no_results_returns_not_found(self):
        """Test that empty results return not_found status."""
        print("\n[TEST 6] Empty query returns proper status")
        result = retrieve_health_interactions(
            extracted_information={'entities': {}, 'label_information': {}},
            adapter_name='local_csv',
            save_outputs=False
        )
        # If no entities, should return not_found or no results
        print(f"  Knowledge status: {result.get('knowledge_status')}")
        self.assert_equal(result.get('knowledge_status'), 'not_found', "Empty query returns 'not_found' status")
    
    def test_semantic_input_handling(self):
        """Test combined semantic input handling."""
        print("\n[TEST 7] Semantic input with multiple fields")
        extracted_information = {
            "entities": {
                "products": ["魚油"],
                "ingredients": ["omega-3"],
            },
            "label_information": {
                "active_or_key_ingredients": ["魚油"],
            },
        }
        result = retrieve_health_interactions(
            extracted_information=extracted_information,
            adapter_name='local_csv',
            save_outputs=False
        )
        interactions = result.get('interaction_results', [])
        self.assert_greater_equal(len(interactions), 1, f"Found {len(interactions)} interactions from semantic input")
    
    def test_severity_classification(self):
        """Test that severity is correctly classified."""
        print("\n[TEST 8] Severity classification")
        results = self.adapter.find_interactions(
            subjects=['魚油'],
            max_results=20
        )
        if results:
            severities = [r.get('severity', 'unknown') for r in results]
            valid_severities = set(['high', 'medium', 'low', 'unknown'])
            all_valid = all(s in valid_severities for s in severities)
            self.assert_equal(all_valid, True, f"All severities are valid: {set(severities)}")
    
    def run_all_tests(self):
        """Run all tests."""
        print("\n" + "=" * 70)
        print("KNOWLEDGE RETRIEVAL TEST SUITE")
        print("=" * 70)
        
        self.test_exact_match_fish_oil()
        self.test_alias_match_deep_sea_fish_oil()
        self.test_alias_match_omega3()
        self.test_case_insensitive_warfarin()
        self.test_fish_oil_with_anticoagulant()
        self.test_no_results_returns_not_found()
        self.test_semantic_input_handling()
        self.test_severity_classification()
        
        print("\n" + "=" * 70)
        print(f"RESULTS: {self.passed} passed, {self.failed} failed")
        print("=" * 70)
        
        return self.failed == 0


if __name__ == "__main__":
    tester = TestKnowledgeRetrieval()
    success = tester.run_all_tests()
    exit(0 if success else 1)
