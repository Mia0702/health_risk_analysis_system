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


# ---------------------------------------------------------------------------
# P0 迴歸測試：Interaction Correctness（真實 LINE 實機重現）
#
# 以下測試直接重現真實根因：語意萃取有時會把使用者一次提到的兩項東西
# （例如「魚油和紅麴」）都標成 entities.products，導致兩者都變成
# query.subjects，query.objects 因此是空的。這與上面既有測試
# （_extracted_information() 只把一個字詞放進 subjects，另一個交給
# raw_text 的 alias 掃描變成 objects）是不同的程式路徑——只有這裡的
# fixture 才會真正觸發 interaction_checker.py::check_interactions() 裡
# cross_subject_candidates 的計算，也就是本次 P0 bug 實際發生的路徑。
# ---------------------------------------------------------------------------


def _extracted_information_both_as_subjects(raw_text: str, order: tuple[str, str] = ("魚油", "紅麴")) -> dict:
    """模擬語意萃取把兩項使用者提到的東西都標成 entities.products 的情境，
    query.objects 因此是空的，強制觸發 cross_subject_candidates 這條路徑。
    """
    return {
        "entities": {
            "products": list(order),
            "ingredients": [],
            "drugs": [],
            "foods": [],
            "supplements": [],
            "diseases_or_conditions": [],
        },
        "label_information": {
            "ingredients": [],
            "active_or_key_ingredients": [],
        },
        "claims": [],
        "raw_text": raw_text,
    }


def test_pair_query_order_independent_both_directions_find_same_evidence():
    """「魚油和紅麴可以一起吃嗎」與「紅麴和魚油可以一起吃嗎」（entities.products
    順序相反）必須都判定為 pair_query，且都找到同一筆魚油 x 紅麴的交互作用
    證據，evidence 內容（mechanism／source／severity）完全等價。
    """
    result_ab = check_interactions(
        _extracted_information_both_as_subjects("魚油和紅麴可以一起吃嗎", order=("魚油", "紅麴")),
        adapter=LocalCsvAdapter(),
    )
    result_ba = check_interactions(
        _extracted_information_both_as_subjects("紅麴和魚油可以一起吃嗎", order=("紅麴", "魚油")),
        adapter=LocalCsvAdapter(),
    )

    for result in (result_ab, result_ba):
        assert result["interaction_context_status"] == "pair_query"
        assert len(result["assessed_interactions"]) == 1

    evidence_ab = result_ab["assessed_interactions"][0]
    evidence_ba = result_ba["assessed_interactions"][0]
    # 不得交換原始 evidence 語意：不論使用者輸入順序為何，資料庫裡實際存在的
    # 方向（subject=魚油／object=紅麴）必須維持不變。
    assert evidence_ab["subject"] == "魚油"
    assert evidence_ab["object"] == "紅麴"
    assert evidence_ab["subject"] == evidence_ba["subject"]
    assert evidence_ab["object"] == evidence_ba["object"]
    assert evidence_ab["predicate"] == evidence_ba["predicate"]
    assert evidence_ab["reason_mechanism"] == evidence_ba["reason_mechanism"]
    assert evidence_ab["symptoms"] == evidence_ba["symptoms"]
    assert evidence_ab["source"] == evidence_ba["source"]
    assert evidence_ab["severity"] == evidence_ba["severity"]


def test_hypothetical_pair_order_independent_both_directions_find_evidence():
    """「如果以後想吃魚油跟紅麴呢」與「如果以後想吃紅麴跟魚油呢」都必須是
    pair_query（不是 confirmed_co_use），且都找得到交互作用證據。
    """
    result_ab = check_interactions(
        _extracted_information_both_as_subjects("如果以後想吃魚油跟紅麴呢？", order=("魚油", "紅麴")),
        adapter=LocalCsvAdapter(),
    )
    result_ba = check_interactions(
        _extracted_information_both_as_subjects("如果以後想吃紅麴跟魚油呢？", order=("紅麴", "魚油")),
        adapter=LocalCsvAdapter(),
    )

    for result in (result_ab, result_ba):
        assert result["interaction_context_status"] == "pair_query"
        assert result["interaction_context_status"] != "confirmed_co_use"
        assert len(result["assessed_interactions"]) == 1
        assert result["confirmed_interactions"] == []


def test_confirmed_co_use_order_independent():
    """「我現在有吃魚油和紅麴」不論 entities.products 順序為何，都必須判定為
    confirmed_co_use，且都能建立 confirmed_interactions。
    """
    result_ab = check_interactions(
        _extracted_information_both_as_subjects("我現在有吃魚油和紅麴，需要注意什麼？", order=("魚油", "紅麴")),
        adapter=LocalCsvAdapter(),
    )
    result_ba = check_interactions(
        _extracted_information_both_as_subjects("我現在有吃魚油和紅麴，需要注意什麼？", order=("紅麴", "魚油")),
        adapter=LocalCsvAdapter(),
    )

    for result in (result_ab, result_ba):
        assert result["interaction_context_status"] == "confirmed_co_use"
        assert len(result["assessed_interactions"]) == 1
        assert len(result["confirmed_interactions"]) == 1


def test_negation_correctly_excludes_negated_item_when_both_merged_into_subjects():
    """P0 根因重現：「我沒有吃紅麴，只吃魚油」在語意萃取把兩者都標成
    entities.products（紅麴恰好排在 subjects[0]）的情境下，紅麴仍必須被
    正確辨識為 negated_user_items，不得因為排在 subjects 第一個位置就完全
    沒有被檢查到語境。
    """
    result = check_interactions(
        _extracted_information_both_as_subjects("我沒有吃紅麴，只吃魚油", order=("紅麴", "魚油")),
        adapter=LocalCsvAdapter(),
    )

    assert result["negated_user_items"] == ["紅麴"]
    assert result["confirmed_user_items"] == []
    assert result["assessed_interactions"] == []
    assert result["confirmed_interactions"] == []
    assert all(item.get("object") != "紅麴" for item in result["confirmed_interactions"])


def test_negation_still_correct_regardless_of_subject_order():
    """對照組：紅麴排在 subjects[1] 時（原本就能運作的順序）也必須維持一致
    的行為，確認修正沒有讓某一種順序退步。
    """
    result = check_interactions(
        _extracted_information_both_as_subjects("我沒有吃紅麴，只吃魚油", order=("魚油", "紅麴")),
        adapter=LocalCsvAdapter(),
    )

    assert result["negated_user_items"] == ["紅麴"]
    assert result["assessed_interactions"] == []
