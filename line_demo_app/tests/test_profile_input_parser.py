"""測試 profile_input_parser.parse_profile_list_input()：個人化安全設定檔
的共用輸入清理函式。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from profile_input_parser import parse_profile_list_input, MAX_ITEMS_PER_CATEGORY, MAX_ITEM_LENGTH


def test_dun_hao_comma_semicolon_split_correctly():
    """測項 7：頓號、逗號、分號可正確分割。"""
    assert parse_profile_list_input("紅麴、葉黃素，魚油；益生菌") == ["紅麴", "葉黃素", "魚油", "益生菌"]


def test_newline_split_correctly():
    assert parse_profile_list_input("紅麴\n葉黃素\n魚油") == ["紅麴", "葉黃素", "魚油"]


def test_skip_tokens_become_empty_list():
    """測項 8：「無」「沒有」「略過」轉為空陣列。"""
    assert parse_profile_list_input("無") == []
    assert parse_profile_list_input("沒有") == []


def test_expanded_skip_tokens_become_empty_list():
    """擴充詞彙：無喔／沒有喔／跳過／不清楚／不想填寫皆視為空陣列。"""
    assert parse_profile_list_input("無喔") == []
    assert parse_profile_list_input("沒有喔") == []
    assert parse_profile_list_input("跳過") == []
    assert parse_profile_list_input("不清楚") == []
    assert parse_profile_list_input("不想填寫") == []
    assert parse_profile_list_input("略過") == []


def test_duplicate_items_are_deduped_preserving_order():
    """測項 9：重複項目會去重，且保留原始出現順序。"""
    assert parse_profile_list_input("紅麴、葉黃素、紅麴、魚油、葉黃素") == ["紅麴", "葉黃素", "魚油"]


def test_does_not_use_llm_or_infer_content():
    """測項 10：不使用 LLM 推測內容——純字串切割，只回傳使用者明確輸入過的
    片段，不會多出任何使用者沒說的項目。
    """
    result = parse_profile_list_input("紅麴")
    assert result == ["紅麴"]
    assert "抗凝血劑" not in result


def test_strips_whitespace_and_nfkc_normalizes():
    assert parse_profile_list_input("　紅麴　, Ｍａｇｎｅｓｉｕｍ ") == ["紅麴", "Magnesium"]


def test_empty_or_none_input_returns_empty_list():
    assert parse_profile_list_input("") == []
    assert parse_profile_list_input(None) == []
    assert parse_profile_list_input("   ") == []


def test_max_20_items_per_category():
    text = "、".join(f"項目{i}" for i in range(30))
    result = parse_profile_list_input(text)
    assert len(result) == MAX_ITEMS_PER_CATEGORY


def test_single_item_max_length_truncated():
    long_item = "a" * 80
    result = parse_profile_list_input(long_item)
    assert result == [long_item[:MAX_ITEM_LENGTH]]
    assert len(result[0]) == MAX_ITEM_LENGTH
