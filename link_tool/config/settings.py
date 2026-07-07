CONNECT_TIMEOUT = 5
READ_TIMEOUT = 30
REQUEST_TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)

MAX_RETRIES = 2
RETRY_BACKOFF_FACTOR = 1.0
RETRY_STATUS_CODES = [429, 500, 502, 503, 504]

REMOVE_TRACKING_PARAMS = True

TRACKING_QUERY_PREFIXES = [
    "utm_",
]

TRACKING_QUERY_KEYS = [
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "guccounter",
    "guce_referrer",
    "guce_referrer_sig",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

DEFAULT_OUTPUT_DIR = "outputs"
MAX_TEXT_LENGTH = 20000
EXTRACTOR_PRIORITY = [
    "json_ld_article_body",
    "trafilatura_precision",
    "beautifulsoup_fallback",
]

MIN_EXTRACTED_TEXT_LENGTH = 80

BOILERPLATE_SECTION_HEADINGS = [
    "更多新聞",
    "更多東森新聞報導",
    "更多相關新聞",
    "延伸閱讀",
    "相關新聞",
    "推薦閱讀",
    "你可能還想看",
    "熱門新聞",
    "看更多",
    "其他人也在看",
    "猜你喜歡",
]

BOILERPLATE_TRIM_MIN_POSITION_RATIO = 0.45

IMAGE_CANDIDATE_KEYWORDS = [
    "保健",
    "食品",
    "維生素",
    "膠囊",
    "錠",
    "醫師",
    "專家",
    "研究",
    "臨床",
    "根治",
    "改善",
    "預防",
    "逆轉",
    "保證",
    "奇蹟",
    "效果",
    "推薦",
    "成分",
    "功效",
    "健康",
    "延壽",
    "多活",
    "癌症",
    "糖尿病",
    "高血壓",
    "高血脂",
]

IMAGE_IGNORE_KEYWORDS = [
    "logo",
    "icon",
    "avatar",
    "emoji",
    "sprite",
    "favicon",
    "blank",
    "pixel",
    "tracking",
]

IMAGE_CANDIDATE_SCORE_THRESHOLD = 0.45
