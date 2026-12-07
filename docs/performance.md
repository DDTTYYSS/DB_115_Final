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

`toilet_name ILIKE '%關鍵字%' OR address ILIKE '%關鍵字%'`，一般 B-tree 無法處理前後都有萬用字元的比對，改用 `pg_trgm` 的 GIN index。

| 情況 | 執行時間 | 執行計畫 |
|---|---|---|
| a. 「臺北車站」，有 trigram index | **0.2 ms** | 兩個 Bitmap Index Scan 做 BitmapOr |
| b. 「臺北車站」，沒有 trigram index | 45–63 ms | Seq Scan |
| c. 「捷運」（兩個字） | 52–125 ms | Seq Scan |

- 三個字以上的關鍵字快約 250 倍。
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

為什麼編輯用樂觀鎖、審核用悲觀鎖：編輯是「使用者開著表單想很久才送出」，不能在這段時間一直持有資料庫的鎖，所以用版本號在送出時檢查；審核與檢舉是「一個請求內讀取後立刻寫入」，鎖只持有幾毫秒，用 `FOR UPDATE` 最直接。
