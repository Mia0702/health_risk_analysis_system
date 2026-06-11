import pytest

from src.link_image_selector import select_candidate_link_images
from src.semantic_result_merger import merge_link_text_and_image_semantics


def test_select_candidate_link_images_filters_and_sorts():
    embedded_images = [
        {
            "image_url": "https://example.com/3.jpg",
            "is_candidate_for_analysis": True,
            "candidate_score": 0.6,
        },
        {
            "image_url": "https://example.com/1.jpg",
            "is_candidate_for_analysis": True,
            "candidate_score": 0.9,
        },
        {
            "image_url": "https://example.com/2.jpg",
            "is_candidate_for_analysis": False,
            "candidate_score": 1.0,
        },
        {
            "image_url": "",
            "is_candidate_for_analysis": True,
            "candidate_score": 0.9,
        },
    ]

    selected = select_candidate_link_images(embedded_images, max_images=2, min_score=0.5)

    assert len(selected) == 2
    assert selected[0]["image_url"] == "https://example.com/1.jpg"
    assert selected[1]["image_url"] == "https://example.com/3.jpg"


def test_merge_link_text_and_image_semantics_combines_entities_and_sources():
    link_semantic = {
        "extracted_information": {
            "entities": {
                "products": ["A"],
                "ingredients": ["X"],
                "brands": ["Brand1"],
                "organizations": [],
                "diseases_or_conditions": ["Cold"],
                "body_parts_or_functions": ["Lungs"],
                "target_groups": ["Adults"],
            },
            "claims": [{"claim_text": "link claim"}],
            "evidence_mentions": [{"evidence_text": "link evidence"}],
            "label_information": {"product_name": "LinkProduct"},
        }
    }

    embedded_image_results = [
        {
            "source_image": {"image_url": "https://example.com/1.jpg"},
            "semantic_extraction_stage": {
                "status": "success",
                "semantic_result": {
                    "extracted_information": {
                        "entities": {
                            "products": ["B", "A"],
                            "ingredients": ["Y"],
                            "brands": ["Brand2"],
                            "organizations": ["Org1"],
                            "diseases_or_conditions": [],
                            "body_parts_or_functions": [],
                            "target_groups": ["Adults"],
                        },
                        "claims": [{"claim_text": "image claim"}],
                        "evidence_mentions": [{"evidence_text": "image evidence"}],
                        "label_information": {"product_name": "ImageProduct"},
                    }
                },
            },
        }
    ]

    merged = merge_link_text_and_image_semantics(link_semantic, embedded_image_results)

    assert merged["combined_entities"]["products"] == ["A", "B"]
    assert merged["combined_entities"]["ingredients"] == ["X", "Y"]
    assert merged["combined_claims"][0]["source"] == "link_text"
    assert merged["combined_claims"][1]["source"] == "embedded_image"
    assert merged["combined_evidence_mentions"][1]["image_url"] == "https://example.com/1.jpg"
    assert merged["combined_label_information"][1]["label_information"]["product_name"] == "ImageProduct"
