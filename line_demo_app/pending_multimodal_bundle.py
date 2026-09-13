"""Professor Release Round B／B.1／B.2 — Pending Multimodal Bundle Store。

Round B.2 Task 1／2：真實 LINE E2E 發現 B.1 的
get_or_create_and_append_image_atomic() 仍然是「OCR／語意萃取完成後才
append」——item_count／source_index 因此還是間接受背景處理完成順序影響
（兩張圖片同時傳入時，OCR 較快完成的那張會先出現在 bundle 裡，導致收圖
receipt 的「目前共 N 張」對不上使用者實際傳送順序）。本輪改為
reserve_image_slot()：在任何耗時操作（download／OCR／Vision／語意萃取）
之前，webhook 收到 LINE image event 的「同步」階段就先 atomic 保留一個
item slot、指派 source_index，之後背景工作只是把已保留好的 item 填值
（fill_reserved_image_item()）或標記失敗（mark_item_processing_failed()），
不再建立新的 list 項目。get_or_create_and_append_image_atomic() 與舊版
全域計數器 mark_image_processing_started／finished／get_processing_count()
已被這套 reservation lifecycle 取代並移除，一律改用
get_item_status_counts()（依 bundle 內每個 item 的 processing_status 即時
計算，不再是脫離 item 本身的獨立全域計數器）。

多張圖片（正面／背面／成分表等）加上後續一句問題，屬於「同一次尚未完成的
分析」，在使用者按下「開始分析」之前，先暫存在這裡。

刻意獨立於 analysis_context.py：兩者 lifecycle 完全不同（見 main.py 的完整
說明）——Pending Bundle 是「分析前」的暫存狀態，使用者還沒决定要不要合併、
要問什麼；Analysis Context 是「分析完成後」，供「查看成分風險」等 postback
延伸查詢使用的暫存結果。混用會讓兩種完全不同語意的暫存資料互相污染。

Round B.1 Task 1：明確三段 lifecycle：
    collecting  → 使用者還在傳照片／補充問題，後端可以先做 OCR／語意萃取，
                  但不得對使用者呈現任何「正式分析」用語（見 main.py）。
    analyzing   → 使用者已按「開始分析」，正式進 retrieval／report 流程；
                  進入這個狀態後，get_active_bundle_for_owner() 視同不存在
                  （回傳 None），避免使用者這時候傳的新照片被誤併入正在
                  分析中的這次結果，也避免「已經在分析的 bundle」被同一個
                  callback 重複 finalize。
    finalized   → 分析完成，opaque bundle_id 仍可查詢（供除錯），但不再是
                  任何使用者的 active bundle，下一張新照片一定會建立新的
                  bundle。

Round B.2.1 Task 1：「ready」是疊加在 collecting 之上的『計算出來』的狀態
（不是 bundle["status"] 的第五個字串值）——所有已保留的 item 都是
ready／failed、且沒有任何還在 reserved／processing 的 item 時，這個 bundle
就「概念上」是 ready。刻意不做成獨立的 status 字串：ready 之後使用者仍然
可以繼續傳照片（會正常併入同一個 bundle），get_active_bundle_for_owner()
的判斷邏輯完全不需要跟著改，只需要另外提供 get_item_status_counts()／
is_bundle_ready() 供 main.py 判斷要不要顯示「已整理完成」提示。

Round B.2.1 Task 2／3：新增 start_requested／ready_notification_sent 兩個
布林欄位與對應的 atomic 操作（request_start_analysis()／
check_and_consume_auto_start()／check_and_consume_ready_notification()），
解決「使用者按下開始分析時還有照片在整理中」的 UX 與 race condition：
不再要求使用者「稍後重新按一次」，而是記錄 start_requested=True，由最後
一張圖片完成整理時的背景工作自動接手觸發 finalize——這兩條路徑
（postback 執行緒／背景 OCR 執行緒）共用同一把 per-owner lock 與同一段
「collecting → analyzing」status check-and-set，天生互斥，不需要額外的
旗標就能保證「兩個背景工作幾乎同時完成時，只有一個會真的觸發
finalize」。

Round B.1 Task 7／8／9：同一個 owner 的「取得或建立 bundle → append 一張
圖片」、「開始分析前確認沒有圖片還在整理中」都必須是同一個 owner 專屬的
atomic critical section，見 _OWNER_LOCKS／get_or_create_and_append_image_atomic()
／mark_image_processing_*()。這是修正真實 LINE 同時傳多張照片時
race condition（兩個並行的 background callback 都看到「還沒有 bundle」而
各自建立一個）的核心。

比賽／demo 版本用最小可用的記憶體內字典＋執行緒鎖實作，重啟 server 就會
清空，不寫入 Supabase，沒有任何跨 process 持久化能力（與 analysis_context.py
同一慣例）。
"""

from __future__ import annotations

import threading
import time
import uuid

# TTL 是「距離上次活動」的 5 分鐘（不是絕對建立時間的 5 分鐘），每次成功
# append 圖片／補充說明／設定問題都會延長，讓使用者慢慢傳好幾張照片不會
# 中途過期；長時間沒有動作才會真的過期。
BUNDLE_TTL_SECONDS = 5 * 60

# 一次最多整理 5 張照片，第 6 張不 crash、不覆蓋前面已收到的照片，由呼叫端
# （main.py）依 append_image_item() 回傳的 accepted=False 顯示提示。
MAX_IMAGES = 5

# bundle_id -> bundle dict。
_STORE: dict[str, dict] = {}
# owner_line_user_id -> bundle_id，避免每次都線性掃描整個 _STORE 才能判斷
# 「這個使用者現在是不是正在 collecting」。
_OWNER_INDEX: dict[str, str] = {}

# Task 7：per-owner lock，保護「get-or-create bundle」＋「append 這張圖片」
# 這整段操作的原子性；同一個使用者的所有 bundle 操作都要透過同一把鎖，不同
# 使用者之間不互相阻塞。
_LOCKS_GUARD = threading.Lock()
_OWNER_LOCKS: dict[str, threading.Lock] = {}


def _get_owner_lock(owner_line_user_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _OWNER_LOCKS.get(owner_line_user_id)
        if lock is None:
            lock = threading.Lock()
            _OWNER_LOCKS[owner_line_user_id] = lock
        return lock


def _purge_expired(now: float | None = None) -> None:
    """機會性清除已過期項目，避免這個 demo 版字典無限成長。"""
    now = now if now is not None else time.time()
    expired_ids = [bundle_id for bundle_id, entry in _STORE.items() if entry["expires_at"] <= now]
    for bundle_id in expired_ids:
        entry = _STORE.pop(bundle_id, None)
        if entry and _OWNER_INDEX.get(entry["owner_line_user_id"]) == bundle_id:
            _OWNER_INDEX.pop(entry["owner_line_user_id"], None)


def get_active_bundle_for_owner(owner_line_user_id: str | None) -> dict | None:
    """判斷「這個使用者現在是不是正在 collecting 一組多圖分析」的唯一入口
    ——沒有 active bundle 時，text／speech／URL 必須完全維持既有 production
    flow（見 main.py 呼叫端），這是最重要的 safety guard，所有呼叫端都必須
    透過這個函式判斷，不得自行猜測或繞過。

    只有 status=="collecting" 且尚未過期的 bundle 才算 active；已經進入
    analyzing／finalize／cancel 的 bundle 一律視為不存在（Task 1：analyzing
    中途傳來的新照片不得被誤併入正在分析的這次結果，會改建立新 bundle）。
    """
    if not owner_line_user_id:
        return None
    _purge_expired()
    bundle_id = _OWNER_INDEX.get(owner_line_user_id)
    if not bundle_id:
        return None
    entry = _STORE.get(bundle_id)
    if entry is None or entry.get("status") != "collecting":
        return None
    if entry["expires_at"] <= time.time():
        return None
    return entry


def create_bundle(owner_line_user_id: str) -> dict:
    """只有收到 image 時才會呼叫這裡建立新的 collecting bundle。

    bundle_id 是不透光的 opaque random id（uuid4 hex）——不得使用 LINE user
    id、產品名稱或 OCR 文字直接當 bundle_id，避免識別碼本身外洩使用者身分
    或分析內容。

    注意：這個函式本身不是 atomic-safe 的唯一入口——真正保證「不會建立
    重複 bundle」的是 get_or_create_and_append_image_atomic()（見下方），
    這裡單獨呼叫時仍會先檢查既有 active bundle，但兩個執行緒各自呼叫
    create_bundle() 仍可能競速，呼叫端（main.py）一律應該透過
    get_or_create_and_append_image_atomic()，不要再自己組合
    「get_active_bundle_for_owner() → create_bundle()」兩步驟。
    """
    _purge_expired()
    existing = get_active_bundle_for_owner(owner_line_user_id)
    if existing is not None:
        return existing
    bundle_id = uuid.uuid4().hex
    now = time.time()
    entry = {
        "bundle_id": bundle_id,
        "owner_line_user_id": owner_line_user_id,
        "created_at": now,
        "updated_at": now,
        "expires_at": now + BUNDLE_TTL_SECONDS,
        "status": "collecting",
        "items": [],
        "supplemental_texts": [],
        # A question-like text waits for an explicit user choice.  It must not
        # silently leave the image workflow or be merged as product evidence.
        "pending_text": None,
        # Professor Release Round B.3 Task A：同一個 collecting session 可以
        # 累積多個問題（見 append_question()），不再只保留「最後一題」。
        # question_text／question_input_type／question_intent 三個舊欄位
        # 保留、繼續同步更新（語意固定是「目前為止最後一個問題」），供尚未
        # 改用 questions[] 的既有呼叫端／測試維持向後相容；真正的
        # multi-question orchestration（見 main.py）一律以 questions[] 為準。
        "questions": [],
        "question_text": None,
        "question_input_type": None,
        "question_intent": None,
        # Round B.2.1 Task 2／4：使用者是否已經按過「開始分析」（即使當時
        # 還有照片在整理中）；是否已經送過一次「已整理完成」通知。兩者都
        # 只能被消費一次，見 check_and_consume_auto_start()／
        # check_and_consume_ready_notification()。
        "start_requested": False,
        "ready_notification_sent": False,
        "all_failed_notice_sent": False,
    }
    _STORE[bundle_id] = entry
    _OWNER_INDEX[owner_line_user_id] = bundle_id
    return entry


def _touch(bundle: dict) -> None:
    """每次 append 圖片／補充說明／設定問題，都延長 TTL（distance-since
    -last-activity），不是固定 5 分鐘的絕對視窗。"""
    now = time.time()
    bundle["updated_at"] = now
    bundle["expires_at"] = now + BUNDLE_TTL_SECONDS


def _resequence_items_by_received_at(bundle: dict) -> None:
    """Task 8：Concurrent Image Ordering——並行處理下，第二張圖片的 OCR
    可能比第一張先完成並先 append，這裡依「原始接收時間」（received_at，
    由 main.py 在 webhook 同步階段就先取好，不是背景任務完成的時間）
    重新排序 items 並重新指派 source_index，確保 logical source order
    永遠是「使用者實際傳送的順序」，不受背景處理完成順序影響。
    """
    bundle["items"].sort(key=lambda item: item.get("received_at") or 0)
    for index, item in enumerate(bundle["items"]):
        item["source_index"] = index


def append_image_item(
    bundle: dict,
    *,
    input_type: str,
    semantic_result: dict,
    label_information: dict,
    entities: dict,
    raw_analysis_text: str,
    received_at: float | None = None,
    line_message_id: str | None = None,
    package_identifiers: list | None = None,
) -> dict:
    """加入一張圖片的語意萃取結果。

    已達 MAX_IMAGES 時不覆蓋、不 crash，直接不接受這張新的（呼叫端依
    accepted=False 顯示「目前一次最多整理 5 張照片」提示，繼續使用已收到
    的前 5 張）。回傳 {"accepted": bool, "item_count": int}。

    received_at：Task 8，應由呼叫端在 webhook 同步階段（收到這則 LINE
    image event 當下）就先取好並往下傳，不是背景 OCR 完成當下才取——這樣
    才能反映「使用者實際傳送順序」，不受背景處理完成先後影響。沒有提供時
    fallback 用呼叫當下的時間（單張圖片或非併發情境不受影響）。
    """
    if len(bundle["items"]) >= MAX_IMAGES:
        return {"accepted": False, "item_count": len(bundle["items"])}
    item = {
        "item_id": uuid.uuid4().hex,
        "source_index": len(bundle["items"]),
        "input_type": input_type,
        "received_at": received_at if received_at is not None else time.time(),
        "line_message_id": line_message_id,
        "semantic_result": semantic_result if isinstance(semantic_result, dict) else {},
        "label_information": label_information if isinstance(label_information, dict) else {},
        "entities": entities if isinstance(entities, dict) else {},
        "raw_analysis_text": raw_analysis_text or "",
        "package_identifiers": package_identifiers if isinstance(package_identifiers, list) else [],
    }
    bundle["items"].append(item)
    _resequence_items_by_received_at(bundle)
    _touch(bundle)
    return {"accepted": True, "item_count": len(bundle["items"])}


def reserve_image_slot(
    owner_line_user_id: str,
    *,
    line_message_id: str | None = None,
    received_at: float | None = None,
) -> tuple[dict, dict]:
    """Round B.2 Task 1：真正修正 race condition 的核心入口——在任何耗時
    操作（download／OCR／Vision／語意萃取）之前，webhook 收到這則 LINE
    image event 的同步階段就呼叫這裡，atomic 取得或建立 collecting
    bundle、保留一個 item slot、依保留當下的 list 長度指派 source_index。
    因為整段操作在拿到 per-owner lock 的當下就完成、且發生在任何背景工作
    開始之前，source_index／item_count 從此不再受背景 OCR／語意萃取完成
    先後順序影響——這是本輪修正「兩張圖片同時傳、收據卡片數字/順序混亂」
    的根本作法，取代 B.1 的 get_or_create_and_append_image_atomic()（那個
    是「OCR 完成後才 append」，仍然間接受完成順序影響）。

    已達 MAX_IMAGES 時不保留新 slot、不覆蓋既有 items（呼叫端依
    accepted=False 顯示「目前一次最多整理 5 張照片」提示）。

    回傳 (bundle, reservation)，reservation 為
    {"accepted": bool, "item_count": int, "item_id": str|None,
     "source_index": int|None}。之後由呼叫端依 item_id 呼叫
    mark_item_processing()／fill_reserved_image_item()／
    mark_item_processing_failed() 更新這個保留好的 item。
    """
    lock = _get_owner_lock(owner_line_user_id)
    with lock:
        bundle = get_active_bundle_for_owner(owner_line_user_id)
        if bundle is None:
            bundle = create_bundle(owner_line_user_id)
        if len(bundle["items"]) >= MAX_IMAGES:
            return bundle, {
                "accepted": False,
                "item_count": len(bundle["items"]),
                "item_id": None,
                "source_index": None,
            }
        source_index = len(bundle["items"])
        item = {
            "item_id": uuid.uuid4().hex,
            "source_index": source_index,
            "input_type": "image",
            "received_at": received_at if received_at is not None else time.time(),
            "line_message_id": line_message_id,
            # Task 2：reserved → processing → ready／failed。main.py 的
            # 收圖 ack 只依 reservation 當下就已知的 source_index／
            # item_count 組字（見 main.py），不需要等這個狀態變成 ready。
            "processing_status": "reserved",
            "semantic_result": {},
            "label_information": {},
            "entities": {},
            "raw_analysis_text": "",
            # Round B.2.1 Task 6：包裝上辨識到的產品字號（deterministic
            # regex 擷取，見 main.py::_extract_package_identifiers()），
            # 與 label_information／entities 平行的一個獨立欄位，不是
            # GPT 語意萃取的一部分——見模組層級說明。
            "package_identifiers": [],
        }
        bundle["items"].append(item)
        _touch(bundle)
        return bundle, {
            "accepted": True,
            "item_count": len(bundle["items"]),
            "item_id": item["item_id"],
            "source_index": source_index,
        }


def _find_item(bundle: dict, item_id: str) -> dict | None:
    for item in bundle.get("items") or []:
        if item.get("item_id") == item_id:
            return item
    return None


def mark_item_processing(bundle: dict, item_id: str) -> bool:
    """Task 2：背景 OCR／語意萃取開始執行時呼叫，reserved → processing。
    回傳是否找到該 item（bundle 可能已過期／item_id 不存在時回傳 False，
    呼叫端不需要因此中斷背景工作，只是狀態無法更新）。"""
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        item = _find_item(bundle, item_id)
        if item is None:
            return False
        item["processing_status"] = "processing"
        return True


def fill_reserved_image_item(
    bundle: dict,
    item_id: str,
    *,
    semantic_result: dict,
    label_information: dict,
    entities: dict,
    raw_analysis_text: str,
    package_identifiers: list | None = None,
    domain_state: str | None = None,
) -> bool:
    """Task 2：OCR／語意萃取成功完成時呼叫，把結果填入這個已保留好的
    item，並轉成 ready。不會新增 list 項目、不會影響其他 item 的
    source_index。

    package_identifiers（Round B.2.1 Task 6）：main.py 用 deterministic
    regex 從這張圖片的 raw OCR 文字擷取出的包裝字號候選列表，與
    label_information／entities 平行儲存，不是 GPT 語意萃取的一部分。

    domain_state（Final Real-LINE Acceptance Defect B）：main.py
    ``_resolve_image_domain_state()`` 算出的這張圖片 domain 分類結果原樣
    存進 item，不是新的生命週期狀態（跟 processing_status 完全獨立）——
    純粹讓之後彙總 bundle 訊息（例如 ready 通知）時，可以知道「這個 ready
    的 item 是不是證據完整的 supplement_or_food，還是只是
    product_related_insufficient」，避免同一輪推播同時出現「部分標示不足
    以可靠辨識」與「已整理完成」這種互相矛盾的訊息。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        item = _find_item(bundle, item_id)
        if item is None:
            return False
        item["semantic_result"] = semantic_result if isinstance(semantic_result, dict) else {}
        item["label_information"] = label_information if isinstance(label_information, dict) else {}
        item["entities"] = entities if isinstance(entities, dict) else {}
        item["raw_analysis_text"] = raw_analysis_text or ""
        item["package_identifiers"] = package_identifiers if isinstance(package_identifiers, list) else []
        item["domain_state"] = domain_state
        item["processing_status"] = "ready"
        _touch(bundle)
        return True


def mark_item_processing_failed(bundle: dict, item_id: str) -> bool:
    """Task 2／4：OCR／語意萃取失敗時呼叫——保留這個 item（帶著
    processing_status="failed"），不 silent drop，讓「開始分析」guard
    可以明確告知使用者「其中 1 張照片整理失敗」，而不是讓使用者傳送的
    照片無聲消失。"""
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        item = _find_item(bundle, item_id)
        if item is None:
            return False
        item["processing_status"] = "failed"
        _touch(bundle)
        return True


def mark_item_excluded_non_domain(bundle: dict, item_id: str) -> bool:
    """RA-3 Section 3：Image Domain Gate——這張圖片經背景分析判斷明顯不是
    保健食品／食品（GENERAL_NON_HEALTH_PRODUCT／CLEARLY_NON_PRODUCT），不
    得進入 merge_bundle_items() 的分析集合。刻意用獨立於 "failed" 的狀態
    （processing_status="excluded_non_domain"），因為這不是「OCR／語意
    萃取技術上失敗」，是「這張圖片本身跟保健食品無關」——兩者的 user-facing
    措辭與「開始分析」guard 的失敗計數不應該混在一起（見 main.py
    _handle_non_domain_image_excluded() 的完整說明）。跟 mark_item_
    processing_failed() 一樣不 silent drop，item 仍保留在 bundle["items"]
    裡供除錯使用，只是不會被 fill_reserved_image_item() 填入任何內容，
    label_information／entities 維持空值，merge_bundle_items() 因此自然
    不會把它納入任何 candidate。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        item = _find_item(bundle, item_id)
        if item is None:
            return False
        item["processing_status"] = "excluded_non_domain"
        _touch(bundle)
        return True


def get_item_status_counts(bundle: dict) -> dict:
    """Task 4：Start Analysis Guard 用——依 bundle 目前每個 item 的
    processing_status 即時算出 {"reserved", "processing", "ready",
    "failed"} 各自的數量。沒有 processing_status 欄位的 item（例如測試或
    未來呼叫端直接用 append_image_item() 手動組出的 item）視為 "ready"
    （向後相容既有直接組 item 的測試慣例）。"""
    counts = {"reserved": 0, "processing": 0, "ready": 0, "failed": 0}
    for item in bundle.get("items") or []:
        status = item.get("processing_status") or "ready"
        counts[status] = counts.get(status, 0) + 1
    return counts


def count_insufficient_evidence_ready_items(bundle: dict) -> int:
    """Final Real-LINE Acceptance Defect B（B3／B4）：is_bundle_ready() 本身
    的定義完全不變（沒有 item 還在 reserved／processing 就算 ready）——這裡
    只是額外統計「已經 ready，但 domain_state 是
    product_related_insufficient」的張數，供 main.py 組 ready 通知文字時
    判斷要不要改用「部分內容還需要補拍」的措辭，不影響 is_bundle_ready()／
    check_and_consume_ready_notification() 既有的 ready 判斷邏輯本身。
    """
    count = 0
    for item in bundle.get("items") or []:
        if item.get("processing_status") == "ready" and item.get("domain_state") == "product_related_insufficient":
            count += 1
    return count


def is_bundle_ready(bundle: dict) -> bool:
    """Task 1：所有已保留的 item 都是 ready／failed、沒有任何一個還在
    reserved／processing，這個 bundle 就「概念上」是 ready（不是獨立的
    status 字串，見模組說明）。空 bundle（還沒有任何 item）視為未 ready。
    """
    counts = get_item_status_counts(bundle)
    if not bundle.get("items"):
        return False
    return counts["reserved"] == 0 and counts["processing"] == 0


def request_start_analysis(bundle: dict) -> dict:
    """Round B.2.1 Task 2／3：使用者按下「開始分析」時呼叫，與
    check_and_consume_auto_start() 共用同一把 per-owner lock，TOCTOU-safe
    地判斷現在是不是已經 ready：

    - 已經 ready、且至少有 1 張 ready 的照片 → 這裡直接 atomic 把 status
      轉成 analyzing，回傳 {"ready": True, "just_started": True,
      "all_failed": False, "counts": ...}，呼叫端立即 finalize（不需要
      使用者重按）。
    - 已經 ready、但全部照片都整理失敗 → 不 transition（沒有東西可以
      分析），回傳 {"ready": True, "just_started": False,
      "all_failed": True, "counts": ...}，bundle 保持 collecting，讓
      使用者可以重新傳送或取消重來。
    - 還沒 ready → 只標記 start_requested=True，回傳
      {"ready": False, "just_started": False, "all_failed": False,
      "counts": ...}；之後最後一張圖片整理完成時，
      check_and_consume_auto_start() 會自動接手轉換，不需要使用者重新按
      一次「開始分析」。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        counts = get_item_status_counts(bundle)
        if counts["reserved"] + counts["processing"] > 0:
            bundle["start_requested"] = True
            _touch(bundle)
            return {"ready": False, "just_started": False, "all_failed": False, "counts": counts}
        if counts["ready"] == 0 and counts["failed"] > 0:
            return {"ready": True, "just_started": False, "all_failed": True, "counts": counts}
        if bundle.get("status") == "collecting":
            bundle["status"] = "analyzing"
            owner = bundle.get("owner_line_user_id")
            if owner and _OWNER_INDEX.get(owner) == bundle["bundle_id"]:
                _OWNER_INDEX.pop(owner, None)
            return {"ready": True, "just_started": True, "all_failed": False, "counts": counts}
        return {"ready": True, "just_started": False, "all_failed": False, "counts": counts}


def check_and_consume_auto_start(bundle: dict) -> bool:
    """Round B.2.1 Task 3：在 fill_reserved_image_item()／
    mark_item_processing_failed() 之後呼叫，檢查是否符合「使用者已按過
    開始分析、且現在所有圖片都整理完成、且至少有 1 張可用」的自動開始
    條件；符合就 atomic 轉成 analyzing 並回傳 True——呼叫端此時、且只有
    此時，才應該去呼叫 finalize。全部照片都整理失敗時不 transition（見
    check_and_consume_all_failed_after_start_requested()）。

    這是本輪的 idempotency guard 本身：即使兩個背景工作幾乎同時完成、都
    呼叫這裡，也只有一個會真的看到 status=="collecting" 而拿到 True，
    另一個會看到 status 已經是 "analyzing" 而回傳 False——不需要額外的
    旗標或重試邏輯。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        if not bundle.get("start_requested"):
            return False
        if bundle.get("status") != "collecting":
            return False
        counts = get_item_status_counts(bundle)
        if counts["reserved"] + counts["processing"] > 0:
            return False
        if counts["ready"] == 0:
            return False
        bundle["status"] = "analyzing"
        owner = bundle.get("owner_line_user_id")
        if owner and _OWNER_INDEX.get(owner) == bundle["bundle_id"]:
            _OWNER_INDEX.pop(owner, None)
        return True


def check_and_consume_all_failed_after_start_requested(bundle: dict) -> bool:
    """Round B.2.1 Task 5：使用者已經按過「開始分析」（start_requested=
    True），但最後一張圖片整理完成時發現全部都失敗——沒有東西可以自動
    分析。只通知一次（all_failed_notice_sent），bundle 保持 collecting，
    不 silent drop：使用者才知道為什麼系統沒有像承諾的那樣自動開始。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        if bundle.get("status") != "collecting":
            return False
        if not bundle.get("start_requested"):
            return False
        counts = get_item_status_counts(bundle)
        if counts["reserved"] + counts["processing"] > 0:
            return False
        if counts["ready"] > 0:
            return False
        if counts["failed"] == 0:
            return False
        if bundle.get("all_failed_notice_sent"):
            return False
        bundle["all_failed_notice_sent"] = True
        return True


def check_and_consume_ready_notification(bundle: dict) -> bool:
    """Round B.2.1 Task 4：所有圖片都整理完成（ready／failed，且至少有 1
    張 ready）、使用者還沒按過「開始分析」時，只發一次「已整理完成」
    通知，不得重複 push。與 check_and_consume_auto_start() 互斥（後者的
    前提是 start_requested=True，這裡的前提是 start_requested 仍是
    False）。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        if bundle.get("status") != "collecting":
            return False
        if bundle.get("start_requested"):
            return False
        if bundle.get("ready_notification_sent"):
            return False
        counts = get_item_status_counts(bundle)
        if counts["reserved"] + counts["processing"] > 0:
            return False
        if counts["ready"] == 0:
            return False
        bundle["ready_notification_sent"] = True
        return True


def append_supplemental_text(bundle: dict, text: str) -> None:
    """一般補充說明（不是明確查詢意圖），不觸發 finalize。"""
    bundle["supplemental_texts"].append(text)
    _touch(bundle)


def set_pending_text(bundle: dict, text: str | None) -> None:
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        if bundle.get("status") != "collecting":
            return
        bundle["pending_text"] = text.strip() if isinstance(text, str) and text.strip() else None
        _touch(bundle)


def consume_pending_text(bundle: dict) -> str | None:
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        value = bundle.get("pending_text")
        bundle["pending_text"] = None
        _touch(bundle)
        return value


def set_question(bundle: dict, *, text: str, input_type: str, intent: str | None = None) -> None:
    """Round B.1 Task 4：使用者問出明確查詢意圖時，只記錄問題與（若已知）
    對應的 intent，不在這裡觸發 finalize——finalize 一律只由使用者明確按
    「開始分析」（start_multimodal_analysis postback）觸發，見 main.py。

    Round B.3：保留這個舊版單一問題入口供既有呼叫端／測試相容使用，內部
    改為呼叫 append_question()，讓沿用舊 API 的呼叫路徑也會正確累積進
    questions[]，不會與新版 multi-question orchestration 的資料來源分裂
    成兩份不同步的狀態。
    """
    append_question(bundle, text=text, input_type=input_type, intent=intent, source=input_type)


def _normalize_question_text_for_dedupe(text: str) -> str:
    """Round B.3 Task D：只做 NFKC 正規化＋去除前後空白的『完全相同』比對，
    不做同義詞／模糊比對——避免長輩重複點擊送出同一句話時被記成兩筆一樣
    的問題與答案，但不得誤判兩句意思相近、但文字不同的問題為重複。
    """
    import unicodedata

    if not isinstance(text, str):
        return ""
    return unicodedata.normalize("NFKC", text).strip()


def append_question(
    bundle: dict,
    *,
    text: str,
    input_type: str,
    intent: str | None = None,
    source: str = "text",
    entities: dict | None = None,
) -> dict:
    """Round B.3 Task A／D：Multi-question Orchestration 的主要寫入入口——
    把一個新問題加進 questions[]，不覆蓋前面已經記錄的問題（修正真實案例
    「一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」這類
    一次問多題、或短時間連續傳多則問題時，後一題覆蓋前一題的 P0
    correctness bug）。

    完全相同（正規化後）的問題重複送出時，不重複 append（回傳
    duplicate=True，附上既有那筆的 question_id），只做 exact／normalized
    exact 比對，不做 fuzzy dedupe。

    仍會同步更新 question_text／question_input_type／question_intent 這
    三個舊欄位（語意固定是「目前為止最後一個問題」），維持向後相容；
    finalize 階段的 multi-question orchestrator 一律以 questions[] 為準，
    不讀這三個舊欄位判斷題數。

    回傳 {"appended": bool, "question_id": str, "duplicate": bool}。
    """
    normalized = _normalize_question_text_for_dedupe(text)
    for existing in bundle.get("questions") or []:
        if _normalize_question_text_for_dedupe(existing.get("text")) == normalized:
            _touch(bundle)
            return {"appended": False, "question_id": existing["question_id"], "duplicate": True}

    question_item = {
        "question_id": uuid.uuid4().hex,
        "text": text,
        "intent": intent,
        "source": source,
        "created_at": time.time(),
        "entities": entities if isinstance(entities, dict) else {},
    }
    bundle.setdefault("questions", []).append(question_item)
    bundle["question_text"] = text
    bundle["question_input_type"] = input_type
    bundle["question_intent"] = intent
    _touch(bundle)
    return {"appended": True, "question_id": question_item["question_id"], "duplicate": False}


def get_bundle(bundle_id: str | None, requesting_owner_id: str | None) -> dict | None:
    """postback（開始分析／取消重來）用的驗證入口。

    找不到／已過期／不是原本的 LINE user，一律回傳 None，不區分原因（沿用
    analysis_context.py 同一套「不得讓使用者從錯誤訊息反推」原則）。
    """
    if not bundle_id:
        return None
    _purge_expired()
    entry = _STORE.get(bundle_id)
    if entry is None:
        return None
    if entry["expires_at"] <= time.time():
        _STORE.pop(bundle_id, None)
        if _OWNER_INDEX.get(entry["owner_line_user_id"]) == bundle_id:
            _OWNER_INDEX.pop(entry["owner_line_user_id"], None)
        return None
    if entry.get("owner_line_user_id") != requesting_owner_id:
        return None
    return entry


def start_analyzing(bundle: dict) -> None:
    """Round B.1 Task 1／5：使用者按下「開始分析」，狀態改為 analyzing——
    這個時間點之後 get_active_bundle_for_owner() 就會視同這個使用者沒有
    active bundle，避免分析中途傳來的新照片被誤併入這次結果（會改建立
    新 bundle），也避免同一個 bundle 被重複 finalize。呼叫端仍要在真正
    finalize 完成後另外呼叫 finalize_bundle()。
    """
    bundle["status"] = "analyzing"
    owner = bundle.get("owner_line_user_id")
    if owner and _OWNER_INDEX.get(owner) == bundle["bundle_id"]:
        _OWNER_INDEX.pop(owner, None)


def finalize_bundle(bundle: dict) -> None:
    """成功 finalize 後標記狀態並清掉 owner index，讓下一張新圖片一定會
    建立新的 bundle，不會自動接到上一個產品。"""
    bundle["status"] = "finalized"
    owner = bundle.get("owner_line_user_id")
    if owner and _OWNER_INDEX.get(owner) == bundle["bundle_id"]:
        _OWNER_INDEX.pop(owner, None)


def cancel_bundle(bundle: dict) -> None:
    """取消重來，只清這一個 bundle，不動 Analysis Context／Profile／其他
    使用者的 bundle。

    Round B.2.1 Task 27-8：除了從 _STORE／_OWNER_INDEX 移除，也要把
    bundle["status"] 標成 "cancelled"——如果這個使用者先前已經按過
    「開始分析」但當時還有照片在整理中（start_requested=True），背景
    執行緒手上仍持有這個 bundle dict 的參照，稍後 OCR 完成時會呼叫
    check_and_consume_auto_start()；那個函式只在 status=="collecting" 時
    才會觸發，"cancelled" 讓它安全地什麼都不做，不會在使用者已經取消後
    又跳出一次分析結果。
    """
    lock = _get_owner_lock(bundle.get("owner_line_user_id"))
    with lock:
        bundle["status"] = "cancelled"
        # Round B.3 Task D：明確清空 questions[]（連同舊版相容欄位），不
        # 讓呼叫端仍持有的這個 bundle dict 參照殘留取消前記錄的問題——即使
        # 之後這個 dict 本身已經從 _STORE／_OWNER_INDEX 移除，不會再被
        # get_active_bundle_for_owner()／get_bundle() 查到。
        bundle["questions"] = []
        bundle["question_text"] = None
        bundle["question_input_type"] = None
        bundle["question_intent"] = None
        bundle["pending_text"] = None
        _STORE.pop(bundle["bundle_id"], None)
        owner = bundle.get("owner_line_user_id")
        if owner and _OWNER_INDEX.get(owner) == bundle["bundle_id"]:
            _OWNER_INDEX.pop(owner, None)


def _reset_store_for_tests() -> None:
    """僅供測試使用：清空整個記憶體儲存，避免測試之間互相污染。"""
    _STORE.clear()
    _OWNER_INDEX.clear()
    with _LOCKS_GUARD:
        _OWNER_LOCKS.clear()
