import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import src.food_drug_conflict_importer as importer
from src.food_drug_conflict_importer import (
    build_food_drug_conflict_params,
    import_food_drug_conflicts_to_neo4j,
    infer_severity,
    load_food_drug_conflict_rows,
)


def test_infer_severity():
    assert infer_severity("可能增加腸胃道出血風險") == "high"
    assert infer_severity("可能影響吸收與藥效") == "medium"
    assert infer_severity("建議間隔使用") == "low"


def test_food_drug_conflict_csv_columns_are_read(tmp_path):
    csv_path = tmp_path / "food_drug_conflicts.csv"
    csv_path.write_text(
        "品項 (Item),禁忌對象/交互作用 (Contraindication),詳細機轉與說明 (Description),文獻來源網址 (Source URL)\n"
        "魚油 禁忌,抗凝血劑,可能影響凝血效果，需諮詢專業醫師,https://example.com/source\n",
        encoding="utf-8",
    )

    rows = load_food_drug_conflict_rows(csv_path)

    assert rows == [
        {
            "item": "魚油 禁忌",
            "contraindication": "抗凝血劑",
            "description": "可能影響凝血效果，需諮詢專業醫師",
            "source_url": "https://example.com/source",
        }
    ]


def test_build_food_drug_conflict_params():
    params = build_food_drug_conflict_params(
        {
            "item": "魚油 禁忌",
            "contraindication": "非類固醇抗發炎藥物（NSAIDs）",
            "description": "一起服用可能增加腸胃道出血風險",
            "source_url": "https://example.com/source",
        }
    )

    assert params["item_name"] == "魚油 禁忌"
    assert params["item_normalized"] == "魚油 禁忌"
    assert params["target_normalized"] == "非類固醇抗發炎藥物(nsaids)"
    assert params["severity"] == "high"
    assert params["source_dataset"] == "food_drug_conflicts_csv"


def test_food_drug_conflict_importer_missing_password_is_clear(monkeypatch):
    monkeypatch.setattr(importer, "NEO4J_PASSWORD", None)

    result = import_food_drug_conflicts_to_neo4j()

    assert result["status"] == "failed"
    assert "NEO4J_PASSWORD is not set" in result["errors"][0]
