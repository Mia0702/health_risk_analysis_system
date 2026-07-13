from knowledge_retrieval.src.interaction_result_selector import select_best_interaction_results


ROWS = [
    {"subject": "魚油", "object": "非類固醇抗發炎藥物（NSAIDs）", "severity": "high"},
    {"subject": "魚油", "object": "降血壓藥物", "severity": "high"},
    {"subject": "魚油", "object": "紅麴", "severity": "medium"},
    {"subject": "魚油", "object": "抗凝血劑", "severity": "medium"},
]


def test_specific_pair_keeps_only_requested_alias_pair():
    result = select_best_interaction_results(ROWS, ["魚油"], ["降血壓藥"], "specific_pair")
    assert [item["object"] for item in result] == ["降血壓藥物"]


def test_specific_pair_not_found_does_not_fall_back_to_subject_rows():
    result = select_best_interaction_results(ROWS, ["魚油"], ["某個不存在的藥"], "specific_pair")
    assert result == []


def test_antihypertensive_aliases_match_same_object():
    for alias in ["高血壓藥", "抗高血壓藥", "antihypertensive", "antihypertensive drugs"]:
        result = select_best_interaction_results(ROWS, ["魚油"], [alias], "specific_pair")
        assert len(result) == 1
        assert result[0]["object"] == "降血壓藥物"


def test_open_ended_sorts_and_keeps_multiple_objects():
    result = select_best_interaction_results(ROWS, ["魚油"], [], "open_ended")
    assert len(result) == 4
    assert result[0]["severity"] == "high"
