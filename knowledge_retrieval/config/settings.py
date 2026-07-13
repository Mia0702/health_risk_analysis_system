from pathlib import Path
import os

from dotenv import load_dotenv

MODULE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = MODULE_ROOT.parent

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(MODULE_ROOT / ".env", override=False)

DATA_DIR = MODULE_ROOT / "data"
OUTPUT_DIR = MODULE_ROOT / "outputs"

SOURCE_CSV_PATH = DATA_DIR / "health_triples_with_reasons.csv"
NORMALIZED_CSV_PATH = DATA_DIR / "health_triples_normalized.csv"
CLAIM_KEYWORDS_CSV_PATH = DATA_DIR / "claim_keywords.csv"
HEALTH_FOOD_PRODUCTS_CSV_PATH = DATA_DIR / "health_food_produce.csv"
OFFICIAL_SOURCES_CSV_PATH = DATA_DIR / "official_sources.csv"
SOURCE_MAPPINGS_CSV_PATH = DATA_DIR / "source_mappings.csv"

GOVERNMENT_DOMAIN_ALLOWLIST = [
    "fda.gov.tw",
    "mohw.gov.tw",
    "hso.mohw.gov.tw",
    "gov.tw",
]

HOSPITAL_DOMAIN_ALLOWLIST = [
    "ntuh.gov.tw",
    "vghtc.gov.tw",
    "vghks.gov.tw",
    "cgh.org.tw",
    "femh.org.tw",
]

DEFAULT_MAX_RESULTS = 20

SUPPORTED_PREDICATES = [
    "Contraindication_Drug",
    "Contraindication_Food",
    "Contraindication_Supplement",
]

KNOWLEDGE_SOURCE_NAME = "local_health_interaction_csv"

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")

DEFAULT_KNOWLEDGE_ADAPTER = os.getenv("DEFAULT_KNOWLEDGE_ADAPTER", "local_csv")

ENABLE_NEO4J_FALLBACK_TO_LOCAL_CSV = True
