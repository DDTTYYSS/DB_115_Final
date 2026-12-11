# 計畫書之後的 schema 修正清單

期末報告的 ER diagram、Relational schema diagram、Data Dictionary 要依這份清單同步修改。實際 schema 以 `db/schema.sql` 為準。

## 助教評論的六點

| 評論 | 處理 | ER | Schema 圖 | Data Dictionary |
|---|---|---|---|---|
| REVIEW 不該出現 `toilet_id` | ER 的 entity 不畫 FK，改由 relationship 表達。**所有 entity 的 FK 橢圓都要拿掉**，不只 REVIEW | 改 | — | — |
| HOLDS 和 HAS_MEMBERSHIP 連在一起 | 分開重畫：HOLDS 連 MANAGING_UNIT 與 TOILET_MANAGEMENT；HAS_MEMBERSHIP 連 USER_ACCOUNT 與 UNIT_MEMBER | 改 | — | — |
| `strated_at` 打錯 | 改為 `started_at` | 改 | — | — |
| UNIT_MEMBER 多 `membership_id`、`left_at` | 刪除。PK 為 `(account_id, unit_id)`，離開以 `member_status = 'Inactive'` 表示 | — | — | 改 |
| REPORT 多 `reply_id`、`announcement_id` | 保留（功能 1.4.1-9 可檢舉回覆與公告），補進 ER 與 schema 圖 | 加兩條 relationship | 加兩欄 | — |
| TOILET 多 `version` | 保留（樂觀鎖），補進 ER 與 schema 圖 | 加 | 加 | — |

ER 上要拿掉的 FK 橢圓：

| Entity | 要拿掉的 attribute |
|---|---|
| UNIT_MEMBER | `account_id`、`unit_id` |
| TOILET | `district_id`、`category_id`、`created_by` |
| TOILET_MANAGEMENT | `toilet_id`、`unit_id`、`claimed_by` |
| TOILET_AMENITY | `toilet_id`、`amenity_id`、`updated_by` |
| OPENING_HOURS | `toilet_id`（weak entity，partial key 為 `weekday`、`period_no`） |
| REVIEW | `toilet_id`、`account_id` |
| REVIEW_REPLY | `review_id`、`replied_by` |
| PHOTO | `toilet_id`、`uploaded_by` |
| TOILET_REVISION | `toilet_id`、`submitted_by`、`reviewed_by` |
| TOILET_REVISION_ITEM | `revision_id`（weak entity，partial key 為 `item_no`） |
| REPORT | `reported_by`、`toilet_id`、`review_id`、`photo_id` |
| FAVORITE | `account_id`、`toilet_id` |
| ANNOUNCEMENT | `toilet_id`、`authored_by` |

## 實作時另外發現的修正

| 項目 | 原因 | ER | Schema 圖 | Data Dictionary |
|---|---|---|---|---|
| OPENING_HOURS 刪除 `is_24_hours` | DD 已約定 24 小時為 00:00–23:59（後改為 00:00–24:00，見下節），此欄重複；原本 ER、schema 有而 DD 沒有 | 刪 | 刪 | — |
| REPORT 的 `reason` | schema、DD 有，ER 漏畫 | 加 | — | — |
| TOILET 新增 `official_no VARCHAR(20) UNIQUE` | 環境部建檔編號，用於追溯資料來源；使用者新增的廁所為 NULL | 加 | 加 | 加 |
| TOILET `official_grade` 的 domain | 真實資料為 {特優級, 優等級, 普通級, 不合格}，計畫書寫的「改善級」實際不存在。目前 CHECK 兩者都允許 | — | — | 改 |
| REVIEW_REPLY `reply_status` 增加 `Hidden` | 回覆被檢舉達門檻時需要與「Manager 自行刪除」區分 | — | — | 改 |
| TOILET_REVISION_ITEM `field_name` 的約定 | 設施用 `amenity:<amenity_id>`、開放時間用 `hours:<weekday>`，見 `docs/api.md` | — | — | 補充說明 |

## 報告文字要跟著改的地方

- **2.5.2 Second Normal Form**：原文說 UNIT_MEMBER 的 PK 是 `membership_id`。改為：PK 是 `(account_id, unit_id)`，`member_status` 與 `joined_at` 描述的是「這個帳號在這個單位」的關係，相依於完整的 composite key，沒有 partial dependency。
- **2.4 Integrity Constraints 第四點**：刪除 `is_24_hours` 後，24 小時開放只靠約定表示（現為 00:00–24:00，見下節）。
- **2.4 第三點**：REPORT 的「恰好一個目標」已用 `CHECK (num_nonnulls(...) = 1)` 實作；「同一帳號對同一目標只能檢舉一次」用五個 partial unique index 實作。
- **OPENING_HOURS 的 `close_time` 須晚於 `open_time`**：跨午夜的時段（例如 22:00–02:00）要拆成當日 22:00–24:00 與隔日 00:00–02:00 兩筆。

## Migration 001（`db/migrations/001_high_priority.sql`）

既有資料庫（由 `db/backup/toilet.sql.gz` 還原）執行這個檔案；新建的資料庫直接用 `db/schema.sql`，已包含以下變更。沒有新增欄位或 foreign key，ER 與 schema 圖不變。

| 項目 | 變更 | 原因 |
|---|---|---|
| 開放時間約定 | 半開區間 `[open_time, close_time)`；全天由 00:00–23:59 改為 00:00–24:00；既有 `close_time = 23:59` 一律改為 24:00 | 舊約定讓 23:59:00–23:59:59 被判為未開放，`BETWEEN` 又讓關門那一刻仍算開放。修改紀錄中的歷史值不改 |
| OPENING_HOURS `ex_opening_hours_overlap` | `EXCLUDE USING gist (toilet_id WITH =, weekday WITH =, timerange(open_time, close_time, '[)') WITH &&)`，需要 `btree_gist` 與自訂 range 型別 `timerange` | 同一天的時段不可重疊（既有資料檢查為 0 組重疊） |
| ANNOUNCEMENT `ck_announcement_published_pair` | `(announcement_status = 'Draft') = (published_at IS NULL)`，取代單向的舊 CHECK；失效時間的 CHECK 改名為 `ck_announcement_expires` | 「Draft 時為 NULL」原本由後端保證 |
| TOILET_REVISION `ck_revision_review_pair`、`ck_revision_reviewer` | 審核者與審核時間同時存在；UserSuggestion 為 Pending 時沒有審核者、Applied／Rejected 時必有；DirectUserEdit 與 ManagerEdit 沒有審核者 | 原本只靠後端 |
| TOILET `ck_toilet_source` | `num_nonnulls(official_no, created_by) = 1` | 官方資料沒有新增者、使用者新增的沒有建檔編號；既有資料完全符合，所以用較強的版本 |
| REPORT 的 `uq_report_*` | `(reported_by, 目標)` 改為 `(目標, reported_by)`；刪除 `idx_report_target_toilet/review/photo`；新增 `idx_report_reporter (reported_by)` | 同一個索引兼顧唯一性與計數；原本 reply、announcement 的計數沒有以目標開頭的索引 |
| ANNOUNCEMENT `idx_announcement_toilet` | 由 `(toilet_id) WHERE status = 'Published'` 改為 `(toilet_id, announcement_id DESC)` | Manager 的公告列表要列出所有狀態 |

刻意不建索引的 FK 欄位：`review_reply.replied_by`、`announcement.authored_by`、`toilet_revision.reviewed_by`、`toilet_management.claimed_by`、`toilet_amenity.updated_by`。沒有查詢以它們為條件，只有刪除帳號時才需要，而帳號只會改為 Closed。

## Migration 002（`db/migrations/002_medium_priority.sql`）

在 001 之後執行，可以重複執行。只新增函式與運算式索引，沒有新增欄位，ER、schema 圖與 Data Dictionary 不變。

| 項目 | 變更 | 原因 |
|---|---|---|
| 函式 `toilet_search_text(name, address)` | `IMMUTABLE`，回傳 `replace(name \|\| chr(31) \|\| address, '台', '臺')` | 官方資料寫「臺」，使用者多半輸入「台」；`chr(31)` 讓關鍵字不會跨越名稱與地址的交界 |
| TOILET `idx_toilet_search_trgm` | `gin (toilet_search_text(toilet_name, address) gin_trgm_ops)`，取代 `idx_toilet_name_trgm`、`idx_toilet_address_trgm` | 查詢與索引使用同一個運算式；後端 `search_pattern()` 對關鍵字做同樣的替換並跳脫 `%`、`_`、`\` |

業務規則同步收緊（程式碼，非 schema）：因檢舉而 Hidden 的評論、回覆、照片不能由作者刪除、修改或重新發表（回 409），避免經由「刪除再重建」恢復公開。
