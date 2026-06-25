from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = MODULE_ROOT.parent

DATA_DIR = MODULE_ROOT / "data"
OUTPUT_DIR = MODULE_ROOT / "outputs"

SOURCE_CSV_PATH = DATA_DIR / "health_triples_with_reasons.csv"
NORMALIZED_CSV_PATH = DATA_DIR / "health_triples_normalized.csv"

DEFAULT_MAX_RESULTS = 20

SUPPORTED_PREDICATES = [
    "Contraindication_Drug",
    "Contraindication_Food",
    "Contraindication_Supplement",
]

KNOWLEDGE_SOURCE_NAME = "local_health_interaction_csv"
