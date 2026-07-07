from src.result_formatter import build_knowledge_result


def test_build_knowledge_result_summary_counts_and_warnings():
    query = {"subjects": ["A"], "objects": ["B"], "predicates": ["Contraindication_Drug"]}
    interactions = [
        {"subject": "A", "object": "B", "predicate": "Contraindication_Drug", "reason_mechanism": "出血"},
        {"subject": "A", "object": "C", "predicate": "Contraindication_Food", "reason_mechanism": "腸胃不適"},
    ]

    result = build_knowledge_result(query=query, interaction_results=interactions)

    assert result["status"] == "success"
    assert result["summary"]["total_found"] == 2
    assert result["summary"]["high_count"] >= 0
    assert isinstance(result["warnings"], list)
    assert result["query"] == query
