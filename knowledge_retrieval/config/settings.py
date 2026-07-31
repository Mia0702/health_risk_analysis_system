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

# TFDA（衛生福利部食品藥物管理署）官方開放資料——健康食品資料集（data.gov.tw dataset 6951）。
# 這是政府公開的「整包下載」資料集，不是即時查詢 API，所以採用「下載一次、本地快取、
# 定期更新」的做法，跟現有 local_csv 交互作用資料集用同一套模式，而不是每次查詢都對外發request。
TFDA_HEALTH_FOOD_API_URL = "https://data.fda.gov.tw/data/opendata/export/19/json"
TFDA_CACHE_PATH = DATA_DIR / "tfda_health_food_cache.json"
TFDA_CACHE_MAX_AGE_DAYS = 7
