from neo4j import GraphDatabase

import difflib
import os
import re

# 已知品牌別名（口語品牌 ↔ 官方登記全銜）。
# 「大研生醫」↔「大研生醫國際股份有限公司」為真實案例：使用者口語只會說
# 「大研生醫」，但官方登記全銜是「大研生醫國際股份有限公司」，兩者必須視為同一品牌。
KNOWN_BRAND_ALIASES: list[set[str]] = [
    {"大研生醫", "大研生醫國際股份有限公司"},
]

# 健康食品許可證字號格式：與 supabase_adapter.py／tfda_adapter.py 的同名函式
# 保持一致邏輯（本專案 adapter 之間不互相 import，是既有慣例）。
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


def _extract_numeric_info_id(raw) -> int | None:
    """source_info_id 在真實 Neo4j 節點裡是像 "InfoId 19" 這種帶前綴的字串，
    這裡取出純數字部分（找不到數字就回傳 None，不猜測、不捏造）。
    """
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw
    match = re.search(r"\d+", str(raw))
    return int(match.group(0)) if match else None


def _brand_matches(candidate_applicant: str | None, requested_brand: str | None) -> bool:
    """判斷候選產品的申請商（applicant）是否等同於使用者指定的品牌。

    規則跟 supabase_adapter.py／tfda_adapter.py 的 _brand_matches 一致：沒指定
    品牌就不過濾；有指定品牌時，必須完全相同（忽略頭尾空白與大小寫）或透過既有
    別名表判定為同一品牌，否則一律視為不符，不可以用「子字串包含」這種模糊方式
    判斷口語品牌與公司全銜是同一家公司。
    """
    if not requested_brand:
        return True
    if not candidate_applicant:
        return False

    normalized_candidate = _normalize_brand_text(candidate_applicant)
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


class Neo4jAdapter:
    def __init__(self):
        uri = os.getenv("NEO4J_URI")
        # 注意：Neo4j Aura 下載的憑證檔案裡叫做 NEO4J_USERNAME，不是 NEO4J_USER。
        # 這裡原本讀錯變數名稱，導致 .env 明明有設定，available 卻永遠是 False。
        user = os.getenv("NEO4J_USERNAME")
        password = os.getenv("NEO4J_PASSWORD")
        self.available = False
        self.driver = None
        if uri and user and password:
            try:
                self.driver = GraphDatabase.driver(uri, auth=(user, password))
                self.driver.verify_connectivity()
                self.available = True
                print("[Neo4j] Connected")
            except Exception as e:
                print("[Neo4j] Connection Failed")
                print(e)

    def find_interactions(
        self,
        subjects: list[str],
        objects: list[str] | None = None,
        predicates: list[str] | None = None,
        max_results: int = 20,
        debug: bool = False,
    ) -> list[dict]:
        raise NotImplementedError(
            "Neo4j adapter is reserved for the next phase."
        )

    def find_product(
        self,
        brand_name,
        product_name,
        max_results=5,
        debug=False
    ):
        if not self.available:
            raise ConnectionError("Neo4j 未連線")

        # 品名比品牌更具辨識度：真實 Product 節點的品牌／申請商欄位是 applicant
        # （完整法人全銜），跟口語品牌常常對不起來，所以資料庫端的查詢優先用
        # 品名撈候選；若同時指定品牌，還要再用 _brand_matches() 嚴格核對申請商
        # 是否相符，不符合就要排除，避免把不同公司的相似產品誤判成同一款。
        if product_name:
            query = """
            MATCH (p:Product)
            WHERE p.name CONTAINS $product
            RETURN p
            LIMIT $limit
            """
            # 品名＋品牌都有指定時，先多撈一些候選，再用 _brand_matches() 核對，
            # 避免真正符合品牌的那筆資料剛好被 max_results 截斷在撈取範圍之外。
            fetch_limit = max(max_results * 5, 20) if brand_name else max_results
            with self.driver.session() as session:
                result = session.run(query, product=product_name, limit=fetch_limit)
                candidates = [record["p"] for record in result]

            if brand_name:
                candidates = [row for row in candidates if _brand_matches(row.get("applicant"), brand_name)]

            if debug:
                print(f"[DEBUG][Neo4jAdapter] find_product 候選 {len(candidates)} 筆（品名={product_name!r}, 品牌={brand_name!r}）")

            return [self._build_product_dict(node) for node in candidates[:max_results]]

        if brand_name:
            query = """
            MATCH (p:Product)
            WHERE p.applicant CONTAINS $brand
            RETURN p
            LIMIT $limit
            """
            with self.driver.session() as session:
                result = session.run(query, brand=brand_name, limit=max_results)
                nodes = [record["p"] for record in result]
            return [self._build_product_dict(node) for node in nodes]

        return []

    @staticmethod
    def _build_product_dict(node) -> dict:
        """把 Neo4j Product 節點統一整理成跟 Supabase／TFDA adapter 一致的
        plain dict 格式（node 本身是 neo4j.graph.Node，不是 dict 的子類別；
        report_agent.py 原本的 `isinstance(found_product, dict)` 防呆會把
        Node 物件整個當成空字典丟棄，等同於 Neo4j 命中的資料完全遺失，
        這裡統一轉成 dict 順便修正這個問題）。

        重要：真實 Neo4j Product 節點的 category 屬性值只有「衛署健食字」
        「衛署健食規字」這兩種（已用 `MATCH (p:Product) RETURN p.category`
        對全部 561 筆節點驗證過），代表的是許可審查法源類別，不是保健功效，
        因此對應到 permit_review_type，approved_health_claim_categories／
        approved_health_claim_text 一律固定為空，除非未來 Neo4j 節點新增
        名稱明確、來源可追溯的保健功效屬性，否則不得由這裡生成任何官方核准
        功效資料。
        """
        name = node.get("name")
        applicant = node.get("applicant")
        license_no = node.get("license_no")
        return {
            "product_name": name,
            "brand_name": applicant,
            "manufacturer": applicant,
            "license_no": license_no,
            "ingredients": [],
            "source_table": "neo4j_product_graph",
            # 保留原始屬性名稱，避免破壞既有依賴這兩個 key 的呼叫端／測試。
            "applicant": applicant,
            "category": node.get("category"),
            "health_food_permit_number": _extract_health_food_permit_number(license_no),
            "permit_review_type": node.get("category"),
            "approved_health_claim_categories": [],
            "approved_health_claim_text": "",
            "record_source": "neo4j",
            "matched_product_name": name,
            "matched_applicant": applicant,
        }

    # -----------------------------------------------------------------
    # Neo4j Product Retrieval Phase 1：Product（健康食品許可資料）／
    # SupplementProduct（錠狀／膠囊食品查驗登記）正式查詢入口，供
    # knowledge_retrieval_service.py::retrieve_product_info() 取代舊版
    # Supabase info_health_food／food_registration_records_* 查詢使用。
    #
    # 與既有 find_product()／_build_product_dict()（ingredient_query 候選
    # 確認流程仍在用，本輪不變動）刻意分開：這裡的統一 schema 明確不把
    # applicant（申請商）當成 brand_name，且會實際走訪
    # CONTAINS／CLAIMS_EFFECT／HAS_CLAIM 關聯取得成分／功效／官方宣稱資料，
    # 不是每一筆候選都固定回傳空陣列。
    # -----------------------------------------------------------------

    @staticmethod
    def _read_official_warning_text(node) -> str | None:
        """Release Acceptance Fix RA-1 Task C：官方紀錄可能有警語／注意
        事項文字（例如「本品含甘草素，可能會與藥物產生交互作用」），但
        本輪無法對真實 Neo4j 做即時 schema 稽核以確認正式屬性名稱，這裡
        用防禦性、唯讀的多候選名稱嘗試讀取，任一個有值就採用；全部沒有
        就安全回傳 None，不臆測、不新增任何屬性。
        """
        for key in ("warning_text", "warning", "precautions", "precaution_text", "注意事項"):
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    @staticmethod
    def _read_name_aliases(node) -> list[str]:
        """Release Candidate R1 Section 11／12：TFDA Product Registry Sync
        新增的 name_aliases 屬性，可能是單一字串或字串陣列（唯讀盤點無法
        事先確認確切型別），這裡統一正規化成 list[str]，找不到就回傳空
        list，不臆測、不捏造別名。
        """
        raw = node.get("name_aliases")
        if raw is None:
            return []
        if isinstance(raw, str):
            return [raw] if raw.strip() else []
        if isinstance(raw, (list, tuple)):
            return [str(v).strip() for v in raw if isinstance(v, str) and v.strip()]
        return []

    @staticmethod
    def _build_health_food_product_dict(node, ingredients: list[str], effects: list[str], claims: list[dict]) -> dict:
        """Product 節點（健康食品許可資料）統一輸出格式。

        不得把 applicant（申請商）當成 brand_name：官方資料裡沒有獨立的
        「品牌」欄位，申請商是登記的法人／公司名稱，兩者是不同概念，因此
        brand_name 固定為 None，avoid 誤導使用者以為這是行銷品牌名稱。

        Release Candidate R1 Section 11：TFDA Product Registry Sync 新增的
        欄位（record_type／license_no_normalized／status／status_suffix_raw／
        status_conflict_flag／license_category／official_product_url／
        official_dataset_url／official_dataset／registration_scope／
        snapshot_date／name_aliases）在這裡一併讀出並回傳；舊欄位（url／
        source_url／category／source_type／source）維持不變、繼續回傳，
        供既有呼叫端 fallback 使用，不得移除。Registry Sync 節點若尚未
        補上某個新欄位，node.get() 一律安全回傳 None／False，不強行推斷。
        """
        name = node.get("name")
        applicant = node.get("applicant")
        license_no = node.get("license_no")
        license_no_text = str(license_no) if license_no is not None else None
        return {
            # record_type 優先使用 Registry Sync 寫入的值，沒有的話沿用
            # 既有的固定字面值（節點類型本身就是 Product，一律是健康食品
            # 許可資料），維持既有呼叫端的預期。
            "record_type": node.get("record_type") or "health_food_permit",
            "product_name": name,
            "matched_product_name": name,
            "brand_name": None,
            "applicant": applicant,
            "matched_applicant": applicant,
            "manufacturer": applicant,
            "license_no": license_no_text,
            "license_no_normalized": node.get("license_no_normalized"),
            "health_food_permit_number": _extract_health_food_permit_number(license_no_text),
            "ingredients": ingredients,
            "effects": effects,
            "claims": claims,
            "category": node.get("category"),
            "permit_review_type": node.get("category"),
            "certificate_status": node.get("status"),
            "status": node.get("status"),
            "status_suffix_raw": node.get("status_suffix_raw"),
            "status_conflict_flag": bool(node.get("status_conflict_flag")),
            "license_category": node.get("license_category"),
            "registration_scope": node.get("registration_scope"),
            "name_aliases": Neo4jAdapter._read_name_aliases(node),
            "official_warning_text": Neo4jAdapter._read_official_warning_text(node),
            "official_product_url": node.get("official_product_url"),
            "official_dataset_url": node.get("official_dataset_url"),
            "official_dataset": node.get("official_dataset"),
            "provenance": node.get("provenance"),
            "snapshot_date": node.get("snapshot_date"),
            "approval_date": node.get("approval_date"),
            "source_dataset_id": node.get("source_dataset_id"),
            "source_info_id": _extract_numeric_info_id(node.get("source_info_id")),
            "source_type": node.get("source_type"),
            # 舊欄位（Registry Sync 之前既有呼叫端已在用）：新欄位缺席時
            # 仍以這些欄位作為 fallback 顯示來源，不得移除。
            "source_url": node.get("official_product_url") or node.get("url"),
            "url": node.get("url"),
            "source": node.get("source"),
            "source_table": "neo4j_product",
            "record_source": "neo4j",
            # 官方核可保健功效目前一律以 CLAIMS_EFFECT 關聯（effects 欄位）為準，
            # 這兩個舊欄位保留給既有呼叫端相容，不重複生成內容。
            "approved_health_claim_categories": [],
            "approved_health_claim_text": "",
        }

    @staticmethod
    def _build_supplement_product_dict(node, ingredients: list[str]) -> dict:
        """SupplementProduct 節點（錠狀／膠囊食品查驗登記）統一輸出格式。

        這不是健康食品許可證，health_food_permit_number 固定為 None，
        不得冒充健康食品許可（見 report_agent.py 對 record_type 的區分文案）。

        Release Candidate R1 Section 11：同 _build_health_food_product_dict()，
        一併讀出 TFDA Product Registry Sync 新增的欄位，舊欄位維持不變。
        """
        name_zh = node.get("name_zh")
        name_en = node.get("name_en")
        applicant = node.get("applicant")
        license_no = node.get("license_no")
        license_no_text = str(license_no) if license_no is not None else None
        return {
            "record_type": node.get("record_type") or "tablet_capsule_registration",
            "product_name": name_zh or name_en,
            "matched_product_name": name_zh or name_en,
            "name_zh": name_zh,
            "name_en": name_en,
            "brand_name": None,
            "applicant": applicant,
            "matched_applicant": applicant,
            "manufacturer": applicant,
            "applicant_address": node.get("applicant_address"),
            "license_no": license_no_text,
            "license_no_normalized": node.get("license_no_normalized"),
            "health_food_permit_number": None,
            "ingredients": ingredients,
            "effects": [],
            "claims": [],
            "status": node.get("status"),
            "status_suffix_raw": node.get("status_suffix_raw"),
            "status_conflict_flag": bool(node.get("status_conflict_flag")),
            "license_category": node.get("license_category"),
            "registration_scope": node.get("registration_scope"),
            "name_aliases": Neo4jAdapter._read_name_aliases(node),
            "official_warning_text": Neo4jAdapter._read_official_warning_text(node),
            "official_product_url": node.get("official_product_url"),
            "official_dataset_url": node.get("official_dataset_url"),
            "official_dataset": node.get("official_dataset"),
            "provenance": node.get("provenance"),
            "snapshot_date": node.get("snapshot_date"),
            "issue_date": node.get("issue_date"),
            "expiry_date": node.get("expiry_date"),
            "source_dataset_id": node.get("source_dataset_id"),
            "source_info_id": _extract_numeric_info_id(node.get("source_info_id")),
            "source_type": node.get("source_type"),
            "source_url": node.get("official_product_url"),
            "source": node.get("source"),
            "source_table": "neo4j_supplement_product",
            "record_source": "neo4j",
            "approved_health_claim_categories": [],
            "approved_health_claim_text": "",
        }

    def find_health_food_product(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 5,
        debug: bool = False,
    ) -> list[dict]:
        """查 Product（健康食品許可資料），一併走訪 CONTAINS／CLAIMS_EFFECT／
        HAS_CLAIM 關聯，回傳統一 schema（record_type="health_food_permit"）。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not product_name and not brand_name:
            return []

        if product_name:
            fetch_limit = max(max_results * 5, 20) if brand_name else max_results
            query = """
            MATCH (p:Product)
            WHERE p.name CONTAINS $product_name
            WITH p LIMIT $limit
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            OPTIONAL MATCH (p)-[:CLAIMS_EFFECT]->(e:Effect)
            OPTIONAL MATCH (p)-[:HAS_CLAIM]->(c:Claim)
            RETURN p, collect(DISTINCT i.name) AS ingredients,
                   collect(DISTINCT e.name) AS effects, collect(DISTINCT c) AS claims
            """
            params = {"product_name": product_name, "limit": fetch_limit}
        else:
            query = """
            MATCH (p:Product)
            WHERE p.applicant CONTAINS $brand_name
            WITH p LIMIT $limit
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            OPTIONAL MATCH (p)-[:CLAIMS_EFFECT]->(e:Effect)
            OPTIONAL MATCH (p)-[:HAS_CLAIM]->(c:Claim)
            RETURN p, collect(DISTINCT i.name) AS ingredients,
                   collect(DISTINCT e.name) AS effects, collect(DISTINCT c) AS claims
            """
            params = {"brand_name": brand_name, "limit": max_results}

        with self.driver.session() as session:
            rows = list(session.run(query, **params))

        candidates = []
        for record in rows:
            node = record["p"]
            if brand_name and not _brand_matches(node.get("applicant"), brand_name):
                continue
            candidates.append(
                self._build_health_food_product_dict(
                    node,
                    ingredients=[name for name in (record["ingredients"] or []) if name],
                    effects=[name for name in (record["effects"] or []) if name],
                    claims=[dict(claim) for claim in (record["claims"] or []) if claim is not None],
                )
            )

        if debug:
            print(
                f"[DEBUG][Neo4jAdapter] find_health_food_product 候選 {len(candidates)} 筆"
                f"（品名={product_name!r}, 品牌={brand_name!r}）"
            )

        return candidates[:max_results]

    def find_supplement_product(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 5,
        debug: bool = False,
    ) -> list[dict]:
        """查 SupplementProduct（錠狀／膠囊食品查驗登記），走訪 CONTAINS 關聯，
        回傳統一 schema（record_type="tablet_capsule_registration"）。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not product_name and not brand_name:
            return []

        if product_name:
            fetch_limit = max(max_results * 5, 20) if brand_name else max_results
            query = """
            MATCH (p:SupplementProduct)
            WHERE p.name_zh CONTAINS $product_name OR p.name_en CONTAINS $product_name
            WITH p LIMIT $limit
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            RETURN p, collect(DISTINCT i.name) AS ingredients
            """
            params = {"product_name": product_name, "limit": fetch_limit}
        else:
            query = """
            MATCH (p:SupplementProduct)
            WHERE p.applicant CONTAINS $brand_name
            WITH p LIMIT $limit
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            RETURN p, collect(DISTINCT i.name) AS ingredients
            """
            params = {"brand_name": brand_name, "limit": max_results}

        with self.driver.session() as session:
            rows = list(session.run(query, **params))

        candidates = []
        for record in rows:
            node = record["p"]
            if brand_name and not _brand_matches(node.get("applicant"), brand_name):
                continue
            candidates.append(
                self._build_supplement_product_dict(
                    node, ingredients=[name for name in (record["ingredients"] or []) if name]
                )
            )

        if debug:
            print(
                f"[DEBUG][Neo4jAdapter] find_supplement_product 候選 {len(candidates)} 筆"
                f"（品名={product_name!r}, 品牌={brand_name!r}）"
            )

        return candidates[:max_results]

    # -----------------------------------------------------------------
    # Release Candidate R1 Section 10-12：Universal Product Verification
    # 專用的精確身分比對輔助查詢——只供新的 Universal Router／Product
    # Verification 路徑呼叫（knowledge_retrieval_service.py::
    # resolve_product_identity_universal()），不影響、也不被既有
    # find_health_food_product()／find_supplement_product()／
    # retrieve_product_info()（ingredient_query／registration_query／
    # effect_query 等既有意圖仍照舊使用）呼叫或依賴。
    # -----------------------------------------------------------------

    def find_by_exact_license_no(self, license_no: str | None, debug: bool = False) -> list[dict]:
        """Section 10 Tier 1：許可證／登記字號精確比對，同時查 Product 與
        SupplementProduct 兩種節點（license_no 在真實資料中可能是字串
        「衛署健食字第A00001號」或數字型登記字號，這裡同時嘗試字串完全
        相同與數字完全相同兩種比對，不做子字串／模糊比對）。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        text = (license_no or "").strip()
        if not text:
            return []

        numeric_value: int | None = None
        digits = re.sub(r"\D", "", text)
        if digits:
            try:
                numeric_value = int(digits)
            except ValueError:
                numeric_value = None

        query = """
        MATCH (p)
        WHERE (p:Product OR p:SupplementProduct)
          AND (toString(p.license_no) = $text OR p.license_no = $numeric_value)
        RETURN p, labels(p) AS node_labels
        LIMIT 10
        """
        with self.driver.session() as session:
            rows = list(session.run(query, text=text, numeric_value=numeric_value))

        results: list[dict] = []
        for record in rows:
            node = record["p"]
            node_labels = record["node_labels"] or []
            if "Product" in node_labels:
                results.append(self._build_health_food_product_dict(node, [], [], []))
            elif "SupplementProduct" in node_labels:
                results.append(self._build_supplement_product_dict(node, []))
        if debug:
            print(f"[DEBUG][Neo4jAdapter] find_by_exact_license_no 候選 {len(results)} 筆（字號={license_no!r}）")
        return results

    def find_health_food_candidates_for_exact_match(
        self, product_name: str, max_results: int = 20, debug: bool = False
    ) -> list[dict]:
        """Section 10 Tier 2/3：不帶品牌條件（避免 _brand_matches() 誤把
        申請商全銜與行銷品牌的差異當成否決依據，見 Section 10「品牌只能是
        輔助訊號，不得單獨否決」）的 CONTAINS 候選查詢，供呼叫端在 Python
        層做嚴格 NFKC 正規化後的精確比對，不在這裡做任何擇一。
        """
        return self.find_health_food_product(None, product_name, max_results=max_results, debug=debug)

    def find_supplement_candidates_for_exact_match(
        self, product_name: str, max_results: int = 20, debug: bool = False
    ) -> list[dict]:
        """同上，SupplementProduct 版本（name_zh／name_en 皆會被 CONTAINS
        搜尋到，涵蓋 Section 10 Tier 5 的英文名稱精確比對需求）。
        """
        return self.find_supplement_product(None, product_name, max_results=max_results, debug=debug)

    def find_health_food_products_with_aliases(self, debug: bool = False) -> list[dict]:
        """Section 12：只回傳確實有 name_aliases 屬性的 Product 節點（真實
        資料量很小，見唯讀盤點 Product name_aliases nodes=11），供呼叫端
        在 Python 層做精確別名比對，不在這裡做任何字串比對或擇一。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        query = "MATCH (p:Product) WHERE p.name_aliases IS NOT NULL RETURN p"
        with self.driver.session() as session:
            rows = list(session.run(query))
        results = [self._build_health_food_product_dict(record["p"], [], [], []) for record in rows]
        if debug:
            print(f"[DEBUG][Neo4jAdapter] find_health_food_products_with_aliases 共 {len(results)} 筆")
        return results

    def find_supplement_products_with_aliases(self, debug: bool = False) -> list[dict]:
        """同上，SupplementProduct 版本（見唯讀盤點 SupplementProduct
        name_aliases nodes=5）。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        query = "MATCH (p:SupplementProduct) WHERE p.name_aliases IS NOT NULL RETURN p"
        with self.driver.session() as session:
            rows = list(session.run(query))
        results = [self._build_supplement_product_dict(record["p"], []) for record in rows]
        if debug:
            print(f"[DEBUG][Neo4jAdapter] find_supplement_products_with_aliases 共 {len(results)} 筆")
        return results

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
            raise ConnectionError("Neo4j 未連線")
        if not brand_name:
            return []

        query = """
        MATCH (p:Product)
        RETURN p
        LIMIT $limit
        """
        with self.driver.session() as session:
            result = session.run(query, limit=200)
            all_nodes = [record["p"] for record in result]

        ranked: list[tuple[float, dict]] = []
        for node in all_nodes:
            applicant = node.get("applicant")
            if not _brand_matches(applicant, brand_name):
                continue
            name = node.get("name")
            ranked.append(
                (
                    _name_similarity(product_name, name),
                    {
                        "name": name,
                        "brand_or_applicant": applicant,
                        "source": "neo4j",
                        "stable_id": f"neo4j:{node.get('license_no')}",
                    },
                )
            )

        ranked.sort(key=lambda item: item[0], reverse=True)
        results = [candidate for _, candidate in ranked[:max_results]]
        if debug:
            print(f"[DEBUG][Neo4jAdapter] find_similar_by_brand 候選 {len(results)} 筆（品牌={brand_name!r}）")
        return results

    def get_by_stable_id(self, opaque_id: str):
        """依 find_similar_by_brand() 產生的 stable_id（扣掉來源前綴後的部分，
        也就是 license_no）精確取得單一產品節點。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not opaque_id:
            return None

        query = """
        MATCH (p:Product)
        WHERE p.license_no = $license_no
        RETURN p
        LIMIT 1
        """
        with self.driver.session() as session:
            result = session.run(query, license_no=opaque_id)
            rows = [record["p"] for record in result]
        return self._build_product_dict(rows[0]) if rows else None

    # -----------------------------------------------------------------
    # 精確產品成分補查專用（ingredient_query 的
    # retrieve_exact_product_ingredient_enrichment()）：只有在身分已經嚴格
    # 比對通過（健康食品許可證字號完全相同，或品名＋申請商都完全相同）時
    # 才會呼叫這裡，回傳這個 Product 節點透過
    # (Product)-[:CONTAINS]->(Ingredient) 關係找到的成分名稱。
    #
    # find_product()／find_similar_by_brand()／_build_product_dict() 完全不
    # 受影響，仍然固定回傳 ingredients=[]：一般的相似／子字串搜尋結果身分
    # 不夠確定，不應該對每一筆候選都額外做關係查詢；只有這個精確查詢方法
    # 才會真的讀取 CONTAINS 關係。
    # -----------------------------------------------------------------

    def get_exact_product_with_ingredients(
        self,
        license_no: str | None = None,
        product_name: str | None = None,
        applicant: str | None = None,
    ) -> dict | None:
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not license_no and not (product_name and applicant):
            return None

        if license_no:
            query = """
            MATCH (p:Product)
            WHERE p.license_no = $license_no
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            RETURN p AS product, collect(DISTINCT i.name) AS ingredient_names
            LIMIT 1
            """
            params = {"license_no": license_no}
        else:
            query = """
            MATCH (p:Product)
            WHERE p.name = $product_name AND p.applicant = $applicant
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            RETURN p AS product, collect(DISTINCT i.name) AS ingredient_names
            LIMIT 1
            """
            params = {"product_name": product_name, "applicant": applicant}

        with self.driver.session() as session:
            result = session.run(query, **params)
            rows = list(result)

        if not rows:
            return None

        record = rows[0]
        product_node = record["product"]
        ingredient_names = [name for name in (record["ingredient_names"] or []) if name]

        name = product_node.get("name")
        applicant_value = product_node.get("applicant")
        license_value = product_node.get("license_no")
        return {
            "product_name": name,
            "matched_product_name": name,
            "matched_applicant": applicant_value,
            "brand_name": applicant_value,
            "license_no": license_value,
            "health_food_permit_number": _extract_health_food_permit_number(license_value),
            "ingredients": ingredient_names,
            "source_url": product_node.get("url"),
            "record_source": "neo4j",
            "ingredient_data_scope": "knowledge_graph_related_ingredients",
        }

    # -----------------------------------------------------------------
    # Phase 2：Neo4j Ingredient → HAS_EFFECT → Effect Retrieval
    # （effect_query「這個成分有什麼作用？」專用，唯讀查詢，不影響既有
    # Product／SupplementProduct／Interaction 查詢）。
    # -----------------------------------------------------------------

    def find_ingredient_effects(self, ingredient_name: str, debug: bool = False) -> dict | None:
        """查 (:Ingredient)-[:HAS_EFFECT]->(:Effect)，回傳這個成分節點目前收錄的
        「相關作用」。找不到就回傳 None，由呼叫端（knowledge_retrieval_service.py）
        組出 not_found 的完整 response contract；這裡只負責唯讀查詢本身。

        Matching 依序嘗試（唯讀盤點已確認：真實節點名稱可能是「魚油(EPA/DHA)」
        這種帶括號全名，使用者常只會說「魚油」，因此第三步沿用既有
        find_product() 系列已經在用的 CONTAINS 子字串比對慣例，不是另外發明
        的模糊比對）：
          1. 精確比對 i.name = ingredient_name。
          2. 安全 normalization 後比對：只處理英文字母大小寫與非語意性空白
             （例如使用者輸入「DH A」），不做任何語意層面的同義詞判斷。
          3. CONTAINS 子字串比對（沿用 find_product／find_health_food_product
             既有慣例）；找到多個不同 Ingredient 節點時，取名稱最短（最貼近
             使用者輸入、最不容易誤把其他成分的複合名稱撈進來）的一筆，
             不臆測、不合併不同成分的作用。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        name = (ingredient_name or "").strip()
        if not name:
            return None

        # Professor Release A2 Task 15／16：唯讀 provenance 盤點確認
        # HAS_EFFECT 關係上確實存在 source_type／source_url 屬性（多數是空字串，
        # 但至少已有實際案例是真正的 web_research＋來源網址），這裡一併帶出
        # 每筆關係自己的 source_type／source_url，不再只回傳作用名稱，讓
        # 呼叫端可以誠實區分「有真實來源」與「沒有」，不得對所有 Effect 都
        # 寫死同一句「系統整理資料：功效.csv」。
        exact_query = """
        MATCH (i:Ingredient)-[r:HAS_EFFECT]->(e:Effect)
        WHERE i.name = $name
        RETURN i.name AS matched_name,
               collect(DISTINCT {name: e.name, source_type: r.source_type, source_url: r.source_url}) AS effect_rows
        """
        normalized_query = """
        MATCH (i:Ingredient)-[r:HAS_EFFECT]->(e:Effect)
        WHERE toUpper(replace(i.name, ' ', '')) = toUpper(replace($name, ' ', ''))
        RETURN i.name AS matched_name,
               collect(DISTINCT {name: e.name, source_type: r.source_type, source_url: r.source_url}) AS effect_rows
        """
        contains_query = """
        MATCH (i:Ingredient)-[r:HAS_EFFECT]->(e:Effect)
        WHERE i.name CONTAINS $name
        WITH i.name AS matched_name,
             collect(DISTINCT {name: e.name, source_type: r.source_type, source_url: r.source_url}) AS effect_rows
        RETURN matched_name, effect_rows
        ORDER BY size(matched_name) ASC
        """

        with self.driver.session() as session:
            rows = list(session.run(exact_query, name=name))
            match_basis = "exact"
            if not rows:
                rows = list(session.run(normalized_query, name=name))
                match_basis = "normalized"
            if not rows:
                rows = list(session.run(contains_query, name=name))
                match_basis = "contains"

        if not rows:
            if debug:
                print(f"[DEBUG][Neo4jAdapter] find_ingredient_effects 查無資料（成分={name!r}）")
            return None

        record = rows[0]
        matched_name = record["matched_name"]
        # 依 effect 名稱去重（同一個 Effect 節點理論上不會有多筆 HAS_EFFECT，
        # 這裡只是防禦性處理），保留 source_type／source_url（空字串視為
        # 沒有真實來源，由呼叫端決定顯示文案，這裡不做任何文案判斷）。
        effects_by_name: dict[str, dict] = {}
        for row in record["effect_rows"] or []:
            effect_name = row.get("name") if isinstance(row, dict) else None
            if not effect_name or effect_name in effects_by_name:
                continue
            effects_by_name[effect_name] = {
                "name": effect_name,
                "source_type": (row.get("source_type") or None) if isinstance(row, dict) else None,
                "source_url": (row.get("source_url") or None) if isinstance(row, dict) else None,
            }
        effects = list(effects_by_name.values())
        if debug:
            print(
                f"[DEBUG][Neo4jAdapter] find_ingredient_effects 命中（成分={name!r} → "
                f"{matched_name!r}，match_basis={match_basis}，作用數={len(effects)}）"
            )
        return {
            "matched_ingredient_name": matched_name,
            "effects": effects,
        }

    # -----------------------------------------------------------------
    # Answer-First, Compact UX Patch Task L：語音 registration_query STT
    # 誤聽候選建議專用（唯讀，不新增 Neo4j schema）。只有在既有嚴格查詢與
    # 既有「完整品名 fallback」都查無資料時，main.py 才會呼叫這裡；候選
    # 一律來自這裡實際查到的 Product／SupplementProduct 節點，不使用 LLM
    # 猜測產品名稱。
    # -----------------------------------------------------------------

    def find_registration_candidates_by_similarity(
        self,
        heard_name: str,
        max_results: int = 1,
        min_similarity: float = 0.5,
        debug: bool = False,
    ) -> list[dict]:
        """對 Product／SupplementProduct 名稱做純文字相似度排序（沿用
        find_similar_by_brand() 已經在用的 difflib.SequenceMatcher 比對
        方式，只是這裡不限定同一品牌，因為 STT 連品牌本身都可能聽錯），
        只回傳相似度達到門檻的候選，找不到夠像的候選就回傳空列表，不勉強
        湊一個答案。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        heard_name = (heard_name or "").strip()
        if not heard_name:
            return []

        with self.driver.session() as session:
            product_rows = list(session.run("MATCH (p:Product) RETURN p LIMIT 500"))
            supplement_rows = list(session.run("MATCH (p:SupplementProduct) RETURN p LIMIT 500"))

        ranked: list[tuple[float, dict]] = []
        for record in product_rows:
            node = record["p"]
            score = _name_similarity(heard_name, node.get("name"))
            if score >= min_similarity:
                ranked.append((score, self._build_health_food_product_dict(node, [], [], [])))
        for record in supplement_rows:
            node = record["p"]
            candidate_name = node.get("name_zh") or node.get("name_en")
            score = _name_similarity(heard_name, candidate_name)
            if score >= min_similarity:
                ranked.append((score, self._build_supplement_product_dict(node, [])))

        ranked.sort(key=lambda item: item[0], reverse=True)
        if debug:
            print(
                f"[DEBUG][Neo4jAdapter] find_registration_candidates_by_similarity "
                f"（聽到={heard_name!r}）候選 {len(ranked)} 筆（門檻 {min_similarity}）"
            )
        return [candidate for _, candidate in ranked[:max_results]]
