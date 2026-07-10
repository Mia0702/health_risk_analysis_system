from __future__ import annotations

from pathlib import Path
import sys

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
for module_name in list(sys.modules):
    if (
        module_name == "src"
        or module_name.startswith("src.")
        or module_name == "config"
        or module_name.startswith("config.")
    ):
        sys.modules.pop(module_name, None)

from src import claim_detector
from src.claim_detector import detect_claim_keywords
from src.claim_keyword_converter import convert_claim_keywords_to_utf8_sig
from src.claim_keyword_loader import load_claim_keywords, normalize_risk_level

ROOT_CURE = "\u6839\u6cbb"
DISEASE_TREATMENT = "\u75be\u75c5\u6cbb\u7642"
TREATMENT_REASON = "\u6d89\u53ca\u75be\u75c5\u6cbb\u7642\u5ba3\u7a31"
NUTRITION = "\u4e00\u822c\u71df\u990a\u88dc\u5145"
HIGH = "\u9ad8"
MEDIUM = "\u4e2d"
LOW = "\u4f4e"


def test_claim_keywords_csv_can_be_read_with_cp950(tmp_path: Path):
    csv_path = tmp_path / "claim_keywords.csv"
    csv_path.write_bytes(
        (
            "keyword,risk_level,category,risk_weight,reason\n"
            f"{ROOT_CURE},High,{DISEASE_TREATMENT},40,{TREATMENT_REASON}\n"
        ).encode("cp950")
    )

    rows = load_claim_keywords(csv_path)

    assert rows == [
        {
            "keyword": ROOT_CURE,
            "risk_level": "high",
            "category": DISEASE_TREATMENT,
            "risk_weight": 40,
            "reason": TREATMENT_REASON,
        }
    ]


def test_convert_claim_keywords_to_utf8_sig(tmp_path: Path):
    source_path = tmp_path / "claim_keywords.csv"
    output_path = tmp_path / "claim_keywords_utf8.csv"
    source_path.write_bytes(
        (
            "keyword,risk_level,category,risk_weight,reason\n"
            f"{ROOT_CURE},High,{DISEASE_TREATMENT},40,{TREATMENT_REASON}\n"
        ).encode("cp950")
    )

    result = convert_claim_keywords_to_utf8_sig(
        source_path=source_path,
        output_path=output_path,
    )

    assert result["detected_encoding"] == "cp950"
    assert result["encoding"] == "utf-8-sig"
    assert result["row_count"] == 1
    assert output_path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert load_claim_keywords(output_path)[0]["keyword"] == ROOT_CURE


def test_detect_claim_keywords_finds_high_risk_keyword():
    text = f"\u9019\u6b3e\u7522\u54c1\u53ef\u4ee5{ROOT_CURE}\u7cd6\u5c3f\u75c5"
    result = detect_claim_keywords(text)

    assert result["claim_keyword_status"] == "found"
    assert any(
        item["keyword"] in {ROOT_CURE, "\u6cbb\u7cd6\u5c3f\u75c5"}
        for item in result["matches"]
    )
    assert result["summary"]["high_count"] >= 1


def test_detect_claim_keywords_not_found_is_not_safe():
    result = detect_claim_keywords(NUTRITION)

    assert result["claim_keyword_status"] == "not_found"
    assert result["matches"] == []
    assert (
        "\u672a\u547d\u4e2d\u95dc\u9375\u8a5e\u4e0d\u4ee3\u8868\u5167\u5bb9\u5b8c\u5168\u6c92\u6709\u98a8\u96aa\u3002"
        in result["warnings"]
    )


def test_normalize_risk_level():
    assert normalize_risk_level("High") == "high"
    assert normalize_risk_level(HIGH) == "high"
    assert normalize_risk_level(MEDIUM) == "medium"
    assert normalize_risk_level(LOW) == "low"
    assert normalize_risk_level("???") == "unknown"


def test_risk_weight_sorts_descending(monkeypatch):
    low_weight = "\u4f4e\u6b0a\u91cd"
    high_weight = "\u9ad8\u6b0a\u91cd"
    monkeypatch.setattr(
        claim_detector,
        "load_claim_keywords",
        lambda: [
            {
                "keyword": low_weight,
                "risk_level": "low",
                "category": "\u63d0\u793a",
                "risk_weight": 5,
                "reason": "low",
            },
            {
                "keyword": high_weight,
                "risk_level": "high",
                "category": DISEASE_TREATMENT,
                "risk_weight": 40,
                "reason": "high",
            },
        ],
    )

    result = detect_claim_keywords(f"{high_weight}\u8207{low_weight}")

    assert [item["keyword"] for item in result["matches"]] == [high_weight, low_weight]
