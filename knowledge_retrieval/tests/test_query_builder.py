from src.query_builder import normalize_semantic_input, build_knowledge_query


def test_normalize_semantic_input_combined_format():
    combined = {
        "combined_entities": {"products": ["ProdA"]},
        "combined_label_information": [
            {"label_information": {"active_or_key_ingredients": ["Ing1"], "ingredients": ["Ing2"]}}
        ],
    }

    normalized = normalize_semantic_input(combined)

    assert "entities" in normalized
    assert "label_information" in normalized
    assert normalized["entities"]["products"] == ["ProdA"]
    assert normalized["label_information"]["active_or_key_ingredients"] == ["Ing1"]
    assert normalized["label_information"]["ingredients"] == ["Ing2"]


def test_build_knowledge_query_collects_subjects_and_objects():
    extracted = {
        "entities": {"drugs": ["DrugX"], "foods": ["FoodY"], "ingredients": ["IngA"]},
        "label_information": {"active_or_key_ingredients": ["Key1"], "ingredients": ["IngB"]},
    }

    query = build_knowledge_query(extracted)

    # subjects should include label_information and entities ingredients/products
    assert "subjects" in query
    assert "objects" in query
    assert "predicates" in query

    assert "Key1" in query["subjects"]
    assert "IngA" in query["subjects"] or "IngB" in query["subjects"]
    assert "DrugX" in query["objects"] or "FoodY" in query["objects"]
