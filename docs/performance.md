# 索引與查詢優化實驗結果

腳本：`db/index_experiment.sql`。做法是在 transaction 內 `DROP INDEX` → `EXPLAIN ANALYZE` → `ROLLBACK`，所以實驗不會真的拿掉索引。

環境：PostgreSQL 16（Docker，macOS），關閉平行查詢，資料已在 buffer 中。資料量：`review` 120 萬筆、`toilet` 4.9 萬筆。下表是連續執行兩次的結果；絕對時間會隨機器浮動，倍數差距才是重點。

## E1 附近搜尋 + 平均評分

臺北車站周邊 1 公里（bounding box 內 739 間廁所），每間即時計算平均評分與評論數，取最近的 100 間。這是使用者最常用的查詢。

| 情況 | 執行時間 | 執行計畫 |
|---|---|---|
| a. 全部索引 | **7–10 ms** | `idx_toilet_geo` 篩出範圍；`idx_review_toilet_rating` Index-Only Scan，Heap Fetches 0 |
| b. 沒有 covering index | 52–91 ms | 改用 `idx_review_toilet_created` 找到列後回表讀 `rating` |
| c. `review` 上沒有任何 `toilet_id` 開頭的索引 | **42–50 秒** | 每間廁所循序掃描一次 120 萬筆的 `review` |
| d. 沒有 `idx_toilet_geo` | 24–35 ms | `toilet` 循序掃描 4.9 萬筆 |

- `CREATE INDEX idx_review_toilet_rating ON review (toilet_id) INCLUDE (rating) WHERE review_status = 'Active'`：partial + covering，平均評分完全不用讀資料表。相對於沒有索引快約 5,000 倍；相對於一般索引快約 5–10 倍。
- `CREATE INDEX idx_toilet_geo ON toilet (latitude, longitude)`：`toilet` 只有 4.9 萬筆，效果約 3–4 倍。

## E2 關鍵字搜尋

`toilet_search_text(toilet_name, address) ILIKE '%關鍵字%'`，一般 B-tree 無法處理前後都有萬用字元的比對，改用 `pg_trgm` 的 GIN index：`idx_toilet_search_trgm ON toilet USING gin (toilet_search_text(toilet_name, address) gin_trgm_ops)`。`toilet_search_text` 把名稱與地址以 `chr(31)` 接起來並把「台」換成「臺」，後端對關鍵字做同樣的替換，所以「台北車站」與「臺北車站」送進資料庫的 pattern 相同（migration 002 之前，「台北車站」找到 0 筆，現在與「臺北車站」同為 44 筆）。

| 情況 | 執行時間 | 執行計畫 |
|---|---|---|
| a. 「臺北車站」，有 trigram index | **0.2 ms** | 一個 Bitmap Index Scan on `idx_toilet_search_trgm`（002 之前是名稱、地址兩個索引做 BitmapOr） |
| b. 「臺北車站」，沒有 trigram index | 45–63 ms | Seq Scan |
| c. 「捷運」（兩個字） | 52–125 ms | Seq Scan |

- 三個字以上的關鍵字快約 250 倍。
- 表中數字是 002 之前（名稱、地址兩個索引）量的。改為單一運算式索引後重跑三次：a 0.11–0.21 ms、b 45.9–63.3 ms、c 48.1–53.6 ms，與上表同一量級，因此不更新。
- **限制**：trigram 需要至少三個字元才能組成一組，兩個字的中文關鍵字（「捷運」「公園」）用不到索引，planner 會選循序掃描。目前資料量下約 50–100 ms，可以接受；資料量再大時要改用支援 bigram 的方案（例如 `pg_bigm`）或全文檢索。

## E3 分析查詢「近期評價下滑的廁所」：兩種寫法

| 寫法 | 執行時間 |
|---|---|
| a. 每間廁所四個相關子查詢（近期筆數、近期平均、先前筆數、先前平均） | 2.0–3.6 秒 |
| b. `GROUP BY toilet_id` 搭配 `FILTER`，`review` 只掃一次 | **0.87–0.99 秒** |

寫法 a 對 4.9 萬間廁所各做數次索引查詢，累計約十萬次以上；寫法 b 一次循序掃描就算完四個彙總。這類「全表彙總」的查詢，循序掃描一次比大量索引查詢快，索引幫不上忙，要靠改寫 SQL。

## E4 Manager 統計

臺北大眾捷運（轄下 368 間廁所）各廁所的平均評分、評論數、低評分比例。

| 情況 | 執行時間 |
|---|---|
| a. 全部索引 | **22–62 ms** |
| b. 沒有 `idx_management_unit` 與 `review` 的 `toilet_id` 索引 | 179–181 ms |

## 資料放大三倍（評論 360 萬筆）

以 `SCALE=3` 另建一個資料庫重做同一份實驗（廁所數不變，評論、使用者、照片、收藏為三倍；資料庫 1.2 GB，其中 `review` 資料 388 MB、索引 535 MB）。

| 情況 | 120 萬筆 | 360 萬筆 |
|---|---|---|
| E1-a 全部索引 | 7–10 ms | 13–24 ms |
| E1-b 沒有 covering index | 52–91 ms | 197–498 ms |
| E1-c 沒有 `toilet_id` 索引 | 42–50 s | 115–165 s |
| E1-d 沒有 `idx_toilet_geo` | 24–35 ms | 31–43 ms |
| E2-a / b / c | 0.2 / 45–63 / 52–125 ms | 0.5–0.7 / 39–42 / 36–40 ms |
| E3-a 相關子查詢 | 2.0–3.6 s | 15.0–15.4 s |
| E3-b `FILTER` | 0.87–0.99 s | 2.2–3.2 s |
| E4-a 全部索引 | 22–62 ms | 150–281 ms |
| E4-b 少兩個索引 | 179–181 ms | 501–505 ms |

- covering index 的時間只增加為約 2 倍，一般索引增加為 3–5 倍：`review` 超過 shared buffers 後，回表的隨機讀取變貴，兩者差距由 5–10 倍擴大到 15–20 倍。
- E3 的兩種寫法差距由約 3 倍擴大到 5–7 倍，理由相同。
- 產生這份資料約需 3 分鐘、記憶體 1.8 GB；`pg_dump | gzip -9` 為 105 MB，超過 GitHub 單一檔案 100 MB 的上限（`SCALE=2` 估計約 70 MB）。
- PostgreSQL 容器預設的 `/dev/shm` 只有 64 MB，這個資料量下 `VACUUM`（平行建索引清理）會失敗：`could not resize shared memory segment ... No space left on device`。`docker-compose.yml` 已設定 `shm_size: 1gb`。

## 實作時學到的事

批次匯入之後要執行 `VACUUM ANALYZE`，否則：

1. **Index-Only Scan 名不符實**：visibility map 還沒建立，PostgreSQL 仍須回表確認每一列是否可見。同樣的 E1-a 在 VACUUM 前是 198 ms，VACUUM 後是 8 ms。
2. **GIN index 變慢**：新增的資料先放在 pending list，查詢時要另外循序掃描它。VACUUM 前 planner 甚至判斷用索引不划算而選了循序掃描。

`db/seed/generate.py` 的最後一步與 README 的還原步驟都已加上 `VACUUM ANALYZE`。

## 交易管理與併行控制

實作在 `backend/app/`，以 `backend/tests/smoke.py` 用兩個執行緒同時送出請求實測。

| 情境 | 做法 | 實測結果 |
|---|---|---|
| 兩個單位同時認領同一間廁所 | 直接 `INSERT`，由 partial unique index `uq_management_active` 保證只有一筆 Active；捕捉 unique violation 回 409 | 201 + 409，資料庫只有一筆 Active |
| 認領與直接編輯同時發生 | 認領與解除管理在同一個 transaction 中讓 `toilet.version` 加 1（先鎖廁所、再動管理關係）；直接編輯更新廁所後再確認一次編輯模式 | 認領尚未 commit 時送出的直接編輯等待後得到 409，資料不變；同時認領與解除管理不會 deadlock |
| 兩人同時編輯同一間廁所 | 樂觀鎖：`UPDATE toilet SET ..., version = version + 1 WHERE toilet_id = ? AND version = ?`，影響 0 列回 409 | 201 + 409，`version` 只加 1 |
| 兩個 Manager 同時審核同一筆建議 | `SELECT ... FOR UPDATE` 鎖住 revision 並確認仍為 Pending，再鎖 toilet、套用、更新狀態，全部在同一個 transaction | 200 + 409，只套用一次 |
| 多人同時檢舉同一目標 | 先 `SELECT ... FOR UPDATE` 鎖住目標，再新增檢舉並計數；達門檻時隱藏目標並將檢舉標為 Resolved | 計數依序為 1、2、3，恰好第三筆觸發隱藏 |
| 同一人重複送出相同檢舉 | partial unique index 擋下 | 201 + 409 |
| 同一人重複評論同一間廁所 | `INSERT ... ON CONFLICT (toilet_id, account_id) DO UPDATE` | 只有一筆 |
| Manager 寫入與解除管理同時發生 | 依「內容列 → 廁所 → 管理關係」上鎖：`lock_managed` 以 `FOR SHARE` 鎖住廁所（與認領／解除的 `UPDATE toilet` 互斥），在同一個 transaction 內重新確認成員資格與管理關係，並以 `FOR SHARE` 鎖住成員資格列 | 解除管理尚未 commit 時送出的回覆、拒絕、公告等待後皆得 403，資料不變；停用成員資格尚未 commit 時送出的核准等待後得 403 |

為什麼編輯用樂觀鎖、審核用悲觀鎖：編輯是「使用者開著表單想很久才送出」，不能在這段時間一直持有資料庫的鎖，所以用版本號在送出時檢查；審核與檢舉是「一個請求內讀取後立刻寫入」，鎖只持有幾毫秒，用 `FOR UPDATE` 最直接。
