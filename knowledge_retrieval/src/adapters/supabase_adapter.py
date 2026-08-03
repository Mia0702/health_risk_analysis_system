from __future__ import annotations

import difflib
import html
import os
import re

from supabase import create_client, Client

# 已知品牌別名（口語品牌 ↔ 官方登記全銜）。
# 「大研生醫」↔「大研生醫國際股份有限公司」為真實案例：使用者口語只會說
# 「大研生醫」，但官方登記全銜是「大研生醫國際股份有限公司」，兩者必須視為同一品牌。
KNOWN_BRAND_ALIASES: list[set[str]] = [
    {"大研生醫", "大研生醫國際股份有限公司"},
]

# 健康食品許可證字號格式：僅接受「衛部/衛署」+「健食字」或「健食規字」+「第…號」。
# 與 tfda_adapter.py 的同名函式保持一致邏輯（本專案 adapter 之間不互相 import，
# 是既有慣例），比對前先收攏所有空白（含全形空白）。
_HEALTH_FOOD_PERMIT_PATTERN = re.compile(r"^(衛部|衛署)健食(?:規)?字第[A-Za-z0-9\-]+號$")


def _extract_health_food_permit_number(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("　", "")
    text = re.sub(r"\s+", "", text)
    if _HEALTH_FOOD_PERMIT_PATTERN.match(text):
        return text
    return None


# 受控的官方保健功效類別白名單（依台灣現行健康食品規格標準／個案審查認可的保健
# 功效項目）。info_health_food.category 欄位可能是「調節血脂, 魚油（規格標準）
# -調節血脂」這種混雜成分／規格標準說明的複合字串，只能從中抽取這份白名單裡的
# 類別名稱，不可以把「魚油」「紅麴」「膠囊」「規格標準」「健康食品」等詞誤判為
# 功效。依字串長度由長到短排序，確保「調節血脂功能」不會被較短的「調節血脂」
# 搶先命中而重複列出兩筆。
_APPROVED_HEALTH_CLAIM_CATEGORY_WHITELIST: list[str] = sorted(
    {
        "調節血脂",
        "調節血脂功能",
        "調節血糖",
        "免疫調節",
        "胃腸功能改善",
        "護肝",
        "延緩衰老功能",
        "骨質保健",
        "牙齒保健",
        "抗疲勞",
        "不易形成體脂肪",
    },
    key=len,
    reverse=True,
)


def extract_approved_health_claim_categories(raw_category) -> list[str]:
    """從 Supabase info_health_food.category 這種可能混雜成分／規格標準說明的
    複合字串中，只抽取受控白名單裡的官方保健功效類別名稱。

    規則：
    - 以逗號（全形／半形）、頓號分隔成片段，逐片段比對。
    - 每個片段只取「最長且有命中」的一個白名單項目（避免「調節血脂」與
      「調節血脂功能」同時出現，只保留較精確的那一個）。
    - 結果依出現順序去重。
    - 無法從白名單可靠比對到任何項目時，回傳空陣列，不可以自行猜測。
    """
    if not raw_category or not isinstance(raw_category, str):
        return []

    segments = re.split(r"[,，、]", raw_category)
    matched: list[str] = []
    for segment in segments:
        segment = segment.strip()
        if not segment:
            continue
        for candidate in _APPROVED_HEALTH_CLAIM_CATEGORY_WHITELIST:
            if candidate in segment:
                if candidate not in matched:
                    matched.append(candidate)
                break
    return matched


def _name_similarity(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _brand_filter_terms(requested_brand: str) -> list[str]:
    """取得用於資料庫端 ILIKE 預篩選的品牌詞彙（含既有別名表裡的變體）。

    表格筆數可能遠超過單次撈取上限（例如 info_health_food 有 400 多筆），
    若不先用品牌縮小範圍，直接撈前 N 筆很可能漏掉真正相符的那一筆。
    這裡只是縮小候選撈取範圍，最終是否真的同一品牌，仍然要靠 _brand_matches()
    嚴格核對，不可以只憑這裡的 ILIKE 結果就當作品牌相符。
    """
    terms = {requested_brand}
    normalized_requested = _normalize_brand_text(requested_brand)
    for alias_group in KNOWN_BRAND_ALIASES:
        normalized_group = {_normalize_brand_text(alias) for alias in alias_group}
        if normalized_requested in normalized_group:
            terms.update(alias_group)
    return list(terms)


def _normalize_brand_text(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().lower()


def _brand_matches(candidate_brand: str | None, requested_brand: str | None) -> bool:
    """判斷候選產品的品牌欄位是否等同於使用者指定的品牌。

    規則（對應「指定品牌產品被其他品牌產品取代」修正需求）：
    - 使用者沒有指定品牌時，不做任何品牌篩選，維持原本只依產品名稱搜尋的行為。
    - 使用者有指定品牌時，候選的品牌必須完全相同（去除頭尾空白、忽略大小寫），
      或是透過既有的品牌別名表判定為同一品牌；除此之外一律視為不符，
      即使產品名稱剛好相似也必須排除，不可以誤把其他品牌的產品當作使用者要問的商品。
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


class SupabaseAdapter:
    """Supabase 產品／官方登記資料查詢介面。

    目前專案裡實際存在的資料表（皆為 TFDA 來源的真實登記資料，不是自建的
    單一 products 表，因此不能直接查詢一張 "products" 表）：
    - info_health_food：健康食品字號登記（license_no/product_name/brand/company/category/status）
    - food_registration_records_23：一般食品登記（approval_no/product_name_zh/product_name_en/
      applicant_name/ingredients，ingredients 是用 ";;" 分隔的英文成分字串）
    - food_registration_records_24：同上，但主鍵欄位叫 registration_no

    find_product() 會依序查這三張表，找到就回傳，找不到就換下一張，
    最後把不同表的欄位統一整理成同一種 dict 格式回傳給上層使用。
    """

    def __init__(self) -> None:
        self.supabase_url = os.getenv("SUPABASE_URL")
        # 注意：Supabase 官方文件與 Supabase 專案頁面下載的憑證都叫做
        # SUPABASE_SERVICE_ROLE_KEY，不是 SUPABASE_SERVICE_KEY。
        # 這裡原本讀錯變數名稱，導致 .env 明明有設定，available 卻永遠是 False。
        self.supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

        self.available = False
        self.client: Client | None = None

        if self.supabase_url and self.supabase_key:
            try:
                self.client = create_client(self.supabase_url, self.supabase_key)
                self.available = True
                print("[Supabase] Connected")
            except Exception as e:
                print("[Supabase] Connection Failed")
                print(e)

    def _search_info_health_food(
        self, brand_name: str | None, product_name: str | None, max_results: int, debug: bool
    ) -> list[dict]:
        # 品名比品牌更具辨識度，且真實登記資料的「品牌／公司」欄位常常是完整法人全銜
        # （例如「台灣糖業股份有限公司」），跟 AI 由對話擷取到的口語品牌（例如「台糖」）
        # 不會是連續子字串，所以資料庫端的查詢還是優先用品名去撈候選。
        #
        # 但如果使用者同時指定了品牌，撈出來的候選還必須再用 _brand_matches()
        # 嚴格核對品牌是否相符，不符合就要排除，避免把「大研生醫」的產品
        # 誤判成「金禾康」的產品（兩者產品名稱可能剛好相似）。
        query = self.client.table("info_health_food").select("*")
        if product_name:
            query = query.ilike("product_name", f"%{product_name}%")
        elif brand_name:
            query = query.or_(f"brand.ilike.%{brand_name}%,company.ilike.%{brand_name}%")
        else:
            return []

        # 品名＋品牌都有指定時，資料庫端只能先用品名撈候選，還需要在 Python 端
        # 用品牌再篩一次，所以要多撈一些候選，避免真正符合品牌的那筆資料
        # 剛好被 max_results 截斷在撈取範圍之外。
        fetch_limit = max(max_results * 5, 20) if (product_name and brand_name) else max_results
        rows = query.limit(fetch_limit).execute().data or []

        if product_name and brand_name:
            rows = [
                row
                for row in rows
                if _brand_matches(row.get("brand"), brand_name)
                or _brand_matches(row.get("company"), brand_name)
            ]

        rows = rows[:max_results]
        if debug:
            print(f"[DEBUG][SupabaseAdapter] info_health_food matches: {len(rows)}")
        return [self._build_info_health_food_product_dict(row) for row in rows]

    @staticmethod
    def _build_info_health_food_product_dict(row: dict) -> dict:
        """info_health_food 資料表的統一產品輸出欄位。

        category 欄位可能是「調節血脂, 魚油（規格標準）-調節血脂」這種混雜
        成分／規格標準說明的複合字串，approved_health_claim_categories 必須
        透過 extract_approved_health_claim_categories() 這個受控清理函式抽取，
        不可以直接把整段 category 當作官方核准保健功效。這張表沒有獨立的
        「保健功效宣稱」完整文字欄位，因此 approved_health_claim_text 固定
        為空字串，不可以自行生成。
        """
        return {
            "product_name": row.get("product_name"),
            "brand_name": row.get("brand"),
            "manufacturer": row.get("company"),
            "license_no": row.get("license_no"),
            "category": row.get("category"),
            "ingredients": [],
            "source_table": "info_health_food",
            "health_food_permit_number": _extract_health_food_permit_number(row.get("license_no")),
            "permit_review_type": None,
            "approved_health_claim_categories": extract_approved_health_claim_categories(row.get("category")),
            "approved_health_claim_text": "",
            "record_source": "supabase",
            "matched_product_name": row.get("product_name"),
            "matched_applicant": row.get("brand") or row.get("company"),
        }

    def _search_food_registration(
        self,
        brand_name: str | None,
        product_name: str | None,
        table_name: str,
        id_column: str,
        max_results: int,
        debug: bool,
    ) -> list[dict]:
        if max_results <= 0:
            return []
        query = self.client.table(table_name).select("*")
        if product_name:
            query = query.or_(
                f"product_name_zh.ilike.%{product_name}%,product_name_en.ilike.%{product_name}%"
            )
        elif brand_name:
            query = query.ilike("applicant_name", f"%{brand_name}%")
        else:
            return []

        # 跟 info_health_food 一樣：品名＋品牌都指定時，先多撈一些候選，
        # 再用 _brand_matches() 嚴格核對品牌，避免不同品牌的相似產品互相取代。
        fetch_limit = max(max_results * 5, 20) if (product_name and brand_name) else max_results
        rows = query.limit(fetch_limit).execute().data or []

        if product_name and brand_name:
            rows = [row for row in rows if _brand_matches(row.get("applicant_name"), brand_name)]

        rows = rows[:max_results]
        if debug:
            print(f"[DEBUG][SupabaseAdapter] {table_name} matches: {len(rows)}")

        products = []
        for row in rows:
            products.append(self._build_food_registration_product_dict(row, table_name, id_column))
        return products

    @staticmethod
    def _build_food_registration_product_dict(row: dict, table_name: str, id_column: str) -> dict:
        """food_registration_records_23/24 是一般食品登記，不是健康食品許可證，
        approval_no／registration_no 一律不符合健康食品許可證格式（由
        _extract_health_food_permit_number() 驗證後自然回傳 None，不需要另外
        寫死），也沒有官方核准保健功效資料。
        """
        raw_ingredients = row.get("ingredients") or ""
        ingredient_list = [
            html.unescape(item.strip())
            for item in raw_ingredients.split(";;")
            if item.strip()
        ]
        return {
            "product_name": row.get("product_name_zh") or row.get("product_name_en"),
            "brand_name": row.get("applicant_name"),
            "manufacturer": row.get("applicant_name"),
            "license_no": row.get(id_column),
            "ingredients": ingredient_list,
            "source_table": table_name,
            "health_food_permit_number": _extract_health_food_permit_number(row.get(id_column)),
            "permit_review_type": None,
            "approved_health_claim_categories": [],
            "approved_health_claim_text": "",
            "record_source": "supabase",
            "matched_product_name": row.get("product_name_zh") or row.get("product_name_en"),
            "matched_applicant": row.get("applicant_name"),
        }

    def find_product(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 5,
        debug: bool = False,
    ) -> list[dict]:
        if not self.available:
            raise ConnectionError("Supabase 未連線")

        matches: list[dict] = []
        matches.extend(
            self._search_info_health_food(brand_name, product_name, max_results, debug)
        )
        if len(matches) < max_results:
            matches.extend(
                self._search_food_registration(
                    brand_name,
                    product_name,
                    "food_registration_records_23",
                    "approval_no",
                    max_results - len(matches),
                    debug,
                )
            )
        if len(matches) < max_results:
            matches.extend(
                self._search_food_registration(
                    brand_name,
                    product_name,
                    "food_registration_records_24",
                    "registration_no",
                    max_results - len(matches),
                    debug,
                )
            )
        return matches[:max_results]

    # -----------------------------------------------------------------
    # 同品牌近似品名候選搜尋（ingredient_query confirmation_required 流程專用）
    #
    # 只有在既有嚴格查詢 find_product() 已經查無資料時才會呼叫這裡；品牌一律
    # 用 _brand_matches()（完全相同或既有別名表）嚴格核對，不同品牌不得成為
    # 候選；品名則放寬為「相似度排序」，因為使用者輸入的用字（例如「德國頂級
    # 魚油」）可能跟官方登記全銜（例如「大研德國極品魚油軟膠囊」）不完全一致。
    # -----------------------------------------------------------------

    def find_similar_by_brand(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 3,
        debug: bool = False,
    ) -> list[dict]:
        if not self.available:
            raise ConnectionError("Supabase 未連線")
        if not brand_name:
            return []

        candidates: list[tuple[float, dict]] = []
        brand_terms = _brand_filter_terms(brand_name)

        info_filter = ",".join(
            f"{field}.ilike.%{term}%" for term in brand_terms for field in ("brand", "company")
        )
        info_rows = (
            self.client.table("info_health_food").select("*").or_(info_filter).limit(200).execute().data or []
        )
        for row in info_rows:
            if not (_brand_matches(row.get("brand"), brand_name) or _brand_matches(row.get("company"), brand_name)):
                continue
            name = row.get("product_name")
            candidates.append(
                (
                    _name_similarity(product_name, name),
                    {
                        "name": name,
                        "brand_or_applicant": row.get("brand") or row.get("company"),
                        "source": "supabase",
                        "stable_id": f"supabase:info_health_food:{row.get('license_no')}",
                    },
                )
            )

        for table_name, id_column in (
            ("food_registration_records_23", "approval_no"),
            ("food_registration_records_24", "registration_no"),
        ):
            applicant_filter = ",".join(f"applicant_name.ilike.%{term}%" for term in brand_terms)
            rows = (
                self.client.table(table_name).select("*").or_(applicant_filter).limit(200).execute().data or []
            )
            for row in rows:
                if not _brand_matches(row.get("applicant_name"), brand_name):
                    continue
                name = row.get("product_name_zh") or row.get("product_name_en")
                candidates.append(
                    (
                        _name_similarity(product_name, name),
                        {
                            "name": name,
                            "brand_or_applicant": row.get("applicant_name"),
                            "source": "supabase",
                            "stable_id": f"supabase:{table_name}:{row.get(id_column)}",
                        },
                    )
                )

        candidates.sort(key=lambda item: item[0], reverse=True)
        results = [candidate for _, candidate in candidates[:max_results]]
        if debug:
            print(f"[DEBUG][SupabaseAdapter] find_similar_by_brand 候選 {len(results)} 筆（品牌={brand_name!r}）")
        return results

    def get_by_stable_id(self, opaque_id: str) -> dict | None:
        """依 find_similar_by_brand() 產生的 stable_id（扣掉來源前綴後的部分）
        精確取得單一產品的完整資料，供使用者確認候選後產生成分報告使用。
        """
        if not self.available:
            raise ConnectionError("Supabase 未連線")
        if not opaque_id or ":" not in opaque_id:
            return None

        table_name, _, id_value = opaque_id.partition(":")

        if table_name == "info_health_food":
            rows = self.client.table("info_health_food").select("*").eq("license_no", id_value).limit(1).execute().data or []
            if not rows:
                return None
            return self._build_info_health_food_product_dict(rows[0])

        id_column = "approval_no" if table_name == "food_registration_records_23" else "registration_no"
        if table_name not in ("food_registration_records_23", "food_registration_records_24"):
            return None
        rows = self.client.table(table_name).select("*").eq(id_column, id_value).limit(1).execute().data or []
        if not rows:
            return None
        return self._build_food_registration_product_dict(rows[0], table_name, id_column)
