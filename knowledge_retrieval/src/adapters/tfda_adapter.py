from __future__ import annotations

import difflib
import json
import re
import time
from datetime import datetime

import requests

from config.settings import (
    TFDA_CACHE_MAX_AGE_DAYS,
    TFDA_CACHE_PATH,
    TFDA_HEALTH_FOOD_API_URL,
)

# 已知品牌別名（口語品牌 ↔ 官方登記全銜）。
# 「大研生醫」↔「大研生醫國際股份有限公司」為真實案例：使用者口語只會說
# 「大研生醫」，但官方登記全銜是「大研生醫國際股份有限公司」，兩者必須視為同一品牌。
KNOWN_BRAND_ALIASES: list[set[str]] = [
    {"大研生醫", "大研生醫國際股份有限公司"},
]

# 健康食品許可證字號格式：僅接受「衛部/衛署」+「健食字」或「健食規字」+「第…號」，
# 一般食品登錄號、資料表流水號、stable_id 都不符合這個格式。
# 比對前會先收攏所有空白（含全形空白），允許「第」與字號之間、字號與「號」
# 之間有任意空白，例如「衛部健食字第 A00458 號」也視為合法格式。
_HEALTH_FOOD_PERMIT_PATTERN = re.compile(r"^(衛部|衛署)健食(?:規)?字第[A-Za-z0-9\-]+號$")


def _extract_health_food_permit_number(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("　", "")
    text = re.sub(r"\s+", "", text)
    if _HEALTH_FOOD_PERMIT_PATTERN.match(text):
        return text
    return None


def _name_similarity(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _normalize_brand_text(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().lower()


def _brand_matches(candidate_brand: str | None, requested_brand: str | None) -> bool:
    """判斷候選產品的品牌（申請商）是否等同於使用者指定的品牌。

    規則跟 supabase_adapter.py 的 _brand_matches 一致：沒指定品牌就不過濾；
    有指定品牌時，必須完全相同（忽略頭尾空白與大小寫）或透過既有別名表判定
    為同一品牌，否則一律視為不符，即使產品名稱剛好相似也要排除。
    """
    if not requested_brand:
        return True
    if not candidate_brand:
        return False

    normalized_candidate = _normalize_brand_text(candidate_brand)
    normalized_requested = _normalize_brand_text(requested_brand)
    if not normalized_candidate or not normalized_requested:
        return False
    if normalized_candidate == normalized_requested:
        return True

    for alias_group in KNOWN_BRAND_ALIASES:
        normalized_group = {_normalize_brand_text(alias) for alias in alias_group}
        if normalized_candidate in normalized_group and normalized_requested in normalized_group:
            return True

    return False


class TfdaAdapter:
    """TFDA（衛生福利部食品藥物管理署）健康食品官方開放資料查詢介面。

    資料來源：data.gov.tw dataset 6951（健康食品資料集），這是政府整包下載的
    開放資料（JSON/CSV/XML），不是即時查詢 API，所以採「下載一次、本地快取、
    超過 TFDA_CACHE_MAX_AGE_DAYS 天就重新下載」的做法，跟現有 local_csv
    交互作用資料集用同一套模式：本地有快取就先用快取，下載失敗就沿用舊快取，
    真的完全沒有資料才視為不可用。

    這是查詢優先順序裡的第三順位（Supabase → Neo4j → TFDA），只有前兩個
    都查無資料時才會用到，確保不是每次查詢都對外發送 HTTP 請求。
    """

    def __init__(self) -> None:
        self.available = False
        self._records: list[dict] = []
        self._load_or_refresh_cache()

    def _load_or_refresh_cache(self) -> None:
        cache_is_stale = True
        if TFDA_CACHE_PATH.exists():
            age_seconds = time.time() - TFDA_CACHE_PATH.stat().st_mtime
            cache_is_stale = age_seconds > TFDA_CACHE_MAX_AGE_DAYS * 86400

        if cache_is_stale:
            downloaded = self._download_and_cache()
            if downloaded:
                self.available = True
                return

        # 下載失敗或還沒到重新下載的時間，就沿用現有快取（如果有的話）。
        if TFDA_CACHE_PATH.exists():
            try:
                self._records = json.loads(TFDA_CACHE_PATH.read_text(encoding="utf-8"))
                self.available = bool(self._records)
            except Exception as e:
                print("[TFDA] 讀取本地快取失敗")
                print(e)
                self.available = False

    def _download_and_cache(self) -> bool:
        try:
            response = requests.get(TFDA_HEALTH_FOOD_API_URL, timeout=30)
            response.raise_for_status()
            records = response.json()
            if not isinstance(records, list) or not records:
                raise ValueError("TFDA 回傳的資料格式不是非空的清單")

            TFDA_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            TFDA_CACHE_PATH.write_text(
                json.dumps(records, ensure_ascii=False), encoding="utf-8"
            )
            self._records = records
            print(f"[TFDA] 已從官方開放資料下載並快取 {len(records)} 筆健康食品資料")
            return True
        except Exception as e:
            print("[TFDA] 下載官方開放資料失敗，將嘗試使用本地舊快取（若存在）")
            print(e)
            return False

    @staticmethod
    def _split_by_lines(raw: str | None) -> list[str]:
        """給警語／注意事項用：這兩欄本來就是用換行分隔「(1)...(2)...」的條列項目，
        不能再用逗號拆，逗號常常出現在同一條警語的句子中間。
        """
        if not raw:
            return []
        normalized = raw.replace("\r\n", "\n")
        parts = [part.strip() for part in normalized.split("\n")]
        return [part for part in parts if part]

    @staticmethod
    def _split_short_list(raw: str | None) -> list[str]:
        """給保健功效／保健功效相關成分用：這兩欄通常是逗號或頓號分隔的短清單。"""
        if not raw:
            return []
        normalized = raw.replace("\r\n", "\n").replace("，", ",").replace("、", ",")
        parts = [part.strip() for part in normalized.replace("\n", ",").split(",")]
        return [part for part in parts if part]

    @staticmethod
    def _cache_updated_at_label() -> str | None:
        """本地快取檔案的更新日期（YYYY-MM-DD），來源為快取檔案的 mtime。

        沒有快取檔案（理論上不該發生，available=True 就代表檔案存在，這裡只是
        防呆）時不可以捏造日期，一律回傳 None。
        """
        if not TFDA_CACHE_PATH.exists():
            return None
        return datetime.fromtimestamp(TFDA_CACHE_PATH.stat().st_mtime).strftime("%Y-%m-%d")

    def find_product(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 5,
        debug: bool = False,
    ) -> list[dict]:
        if not self.available:
            raise ConnectionError("TFDA 本地快取尚未就緒（下載失敗且無舊快取可用）")

        # 品名比品牌更具辨識度，原因跟 Supabase adapter 一樣：
        # 官方登記的「申請商」是完整法人全銜，跟口語品牌常常對不起來。
        if product_name:
            needle = product_name
            field = "中文品名"
        elif brand_name:
            needle = brand_name
            field = "申請商"
        else:
            return []

        candidates = []
        for row in self._records:
            value = row.get(field, "")
            if needle in value:
                candidates.append(row)

        # 品名＋品牌都有指定時，還要再用 _brand_matches() 核對「申請商」，
        # 避免把品名相似但品牌不同的產品誤判成同一款
        # （例如「大研生醫」與「金禾康」的「德國頂級魚油」不可以互相取代）。
        if product_name and brand_name:
            candidates = [row for row in candidates if _brand_matches(row.get("申請商"), brand_name)]

        matches = candidates[:max_results]

        if debug:
            print(f"[DEBUG][TfdaAdapter] 查詢欄位={field}, 關鍵字={needle!r}, 找到 {len(matches)} 筆")

        cache_updated_at = self._cache_updated_at_label()

        return [self._build_product_dict(row, cache_updated_at) for row in matches]

    def _build_product_dict(self, row: dict, cache_updated_at: str | None) -> dict:
        """統一的產品輸出欄位（見唯讀資料語意檢查結論）：
        - health_food_permit_number：只接受「衛部/衛署健食(規)?字第…號」格式。
        - permit_review_type：對應 TFDA 原始「類別」欄位（審查法源類別，例如
          「衛署健食字」／「衛署健食規字」），不是保健功效。
        - approved_health_claim_categories：對應「保健功效」，拆分＋去重，
          只列出官方核准的保健功效類別本身，不擴寫。
        - approved_health_claim_text：對應「保健功效宣稱」，保留官方原文，
          不由 AI 改寫。
        既有欄位（category／claimed_effect_detail 等）維持不變，避免破壞
        其他呼叫端。report_agent.py 不得再用 category 當作官方核准保健功效。
        """
        approved_categories = []
        for item in self._split_short_list(row.get("保健功效")):
            if item not in approved_categories:
                approved_categories.append(item)

        return {
            "product_name": row.get("中文品名"),
            "brand_name": row.get("申請商"),
            "manufacturer": row.get("申請商"),
            "license_no": row.get("許可證字號"),
            "category": row.get("保健功效"),
            "ingredients": self._split_short_list(row.get("保健功效相關成分")),
            "warnings": self._split_by_lines(row.get("警語")),
            "precautions": self._split_by_lines(row.get("注意事項")),
            "claimed_effect_detail": row.get("保健功效宣稱"),
            "certificate_status": row.get("證況"),
            "source_url": row.get("網址"),
            "source_table": "tfda_health_food_opendata",
            "cache_updated_at": cache_updated_at,
            "health_food_permit_number": _extract_health_food_permit_number(row.get("許可證字號")),
            "permit_review_type": row.get("類別"),
            "approved_health_claim_categories": approved_categories,
            "approved_health_claim_text": (row.get("保健功效宣稱") or "").strip(),
            "record_source": "tfda",
            "matched_product_name": row.get("中文品名"),
            "matched_applicant": row.get("申請商"),
        }

    # -----------------------------------------------------------------
    # 同品牌近似品名候選搜尋（ingredient_query confirmation_required 流程專用）
    #
    # 只有在既有嚴格查詢 find_product() 已經查無資料時才會呼叫這裡；品牌一律
    # 用 _brand_matches()（完全相同或既有別名表）嚴格核對，不同品牌不得成為
    # 候選；品名則放寬為「相似度排序」。
    # -----------------------------------------------------------------

    def find_similar_by_brand(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 3,
        debug: bool = False,
    ) -> list[dict]:
        if not self.available:
            raise ConnectionError("TFDA 本地快取尚未就緒（下載失敗且無舊快取可用）")
        if not brand_name:
            return []

        ranked: list[tuple[float, dict]] = []
        for row in self._records:
            if not _brand_matches(row.get("申請商"), brand_name):
                continue
            name = row.get("中文品名")
            ranked.append(
                (
                    _name_similarity(product_name, name),
                    {
                        "name": name,
                        "brand_or_applicant": row.get("申請商"),
                        "source": "tfda",
                        "stable_id": f"tfda:{row.get('許可證字號')}",
                    },
                )
            )

        ranked.sort(key=lambda item: item[0], reverse=True)
        results = [candidate for _, candidate in ranked[:max_results]]
        if debug:
            print(f"[DEBUG][TfdaAdapter] find_similar_by_brand 候選 {len(results)} 筆（品牌={brand_name!r}）")
        return results

    def get_by_stable_id(self, opaque_id: str) -> dict | None:
        """依 find_similar_by_brand() 產生的 stable_id（扣掉來源前綴後的部分，
        也就是許可證字號）精確取得單一產品的完整資料。
        """
        if not self.available:
            raise ConnectionError("TFDA 本地快取尚未就緒（下載失敗且無舊快取可用）")
        if not opaque_id:
            return None

        for row in self._records:
            if row.get("許可證字號") == opaque_id:
                return self._build_product_dict(row, self._cache_updated_at_label())
        return None
