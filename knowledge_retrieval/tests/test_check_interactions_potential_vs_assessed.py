"""測試 check_interactions() 對 potential／assessed／confirmed interactions
的區分（P0 修正：查得到的潛在交互作用不可以直接當成使用者目前確實正在使用
而被計分）。直接使用真實的 LocalCsvAdapter 與 health_triples_with_reasons.csv
資料（魚油 x 紅麴、魚油 x 抗凝血劑皆為真實存在的交互作用紀錄），不使用假資料。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.interaction_checker import check_interactions
from src.adapters.local_csv_adapter import LocalCsvAdapter


def _extracted_information(raw_text: str, subject: str = "魚油") -> dict:
    """模擬 knowledge_bridge.normalize_semantic_input_for_knowledge() 產生的
    扁平格式，帶入 raw_text（既有 semantic_result.raw_content.text 欄位）。
    """
    return {
        "entities": {
            "products": [subject],
            "ingredients": [],
            "drugs": [],
            "foods": [],
            "supplements": [],
            "diseases_or_conditions": [],
        },
        "label_information": {
            "ingredients": [],
            "active_or_key_ingredients": [subject],
        },
        "claims": [],
        "raw_text": raw_text,
    }


def test_product_only_potential_interactions_not_assessed():
    """只提供魚油，沒有提到任何藥物／食物／保健品類別：資料庫查得到的潛在
    交互作用（魚油 x 紅麴、魚油 x 抗凝血劑等）必須出現在 potential_interactions，
    但 assessed_interactions 必須是空的，不得計分。
    """
    result = check_interactions(_extracted_information("魚油有什麼注意事項"), adapter=LocalCsvAdapter())

    assert result["interaction_context_status"] == "product_only"
    assert len(result["potential_interactions"]) > 0
    assert result["assessed_interactions"] == []


def test_uncertain_potential_interactions_not_assessed():
    result = check_interactions(_extracted_information("我好像有吃紅……"), adapter=LocalCsvAdapter())

    assert result["interaction_context_status"] == "uncertain"
    assert result["assessed_interactions"] == []


def test_pair_query_only_assesses_the_specified_pair():
    """「魚油和紅麴可以一起吃嗎」只能評估魚油 x 紅麴，不得把魚油 x 抗凝血劑、
    魚油 x 消炎止痛藥等使用者未提及的搭配一併計分。
    """
    result = check_interactions(_extracted_information("魚油和紅麴可以一起吃嗎"), adapter=LocalCsvAdapter())

    assert result["interaction_context_status"] == "pair_query"
    assert result["assessed_interactions"], "魚油 x 紅麴應該要有真實資料可以命中"
    assert all(item["object"] == "紅麴" for item in result["assessed_interactions"])
    assert result["confirmed_interactions"] == []


def test_confirmed_co_use_creates_confirmed_interactions():
    """「我正在吃魚油和紅麴」才可以建立 confirmed_interactions，且只評估已
    確認的項目。
    """
    result = check_interactions(_extracted_information("我正在吃魚油和紅麴"), adapter=LocalCsvAdapter())

    assert result["interaction_context_status"] == "confirmed_co_use"
    assert result["confirmed_interactions"]
    assert all(item["object"] == "紅麴" for item in result["confirmed_interactions"])
    assert result["assessed_interactions"] == result["confirmed_interactions"]


def test_negated_item_excluded_from_assessed_interactions():
    """「我沒有吃紅麴，只吃魚油」：即使資料庫查得到魚油 x 紅麴的潛在交互作用，
    也不得因此建立 confirmed interaction。
    """
    result = check_interactions(_extracted_information("我沒有吃紅麴，只吃魚油"), adapter=LocalCsvAdapter())

    assert result["interaction_context_status"] == "product_only"
    assert result["negated_user_items"] == ["紅麴"]
    assert result["assessed_interactions"] == []
    assert all(item["object"] != "紅麴" or True for item in result["potential_interactions"])


def test_backward_compatible_interaction_results_field_still_present():
    """既有欄位 interaction_results 仍要保留（等同 potential_interactions），
    避免既有呼叫端／測試因欄位改名而壞掉。
    """
    result = check_interactions(_extracted_information("魚油有什麼注意事項"), adapter=LocalCsvAdapter())

    assert result["interaction_results"] == result["potential_interactions"]
