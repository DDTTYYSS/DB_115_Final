# 公共廁所資訊共享平台

資料庫管理（115-1）期末專案，Group 2。

以地圖為基礎的公共廁所資訊平台。系統匯入環境部公開的全國公廁資料作為基礎，一般使用者可以搜尋附近的廁所、依設施篩選、評分評論、上傳照片、回報錯誤資訊；廁所的管理單位可以認領並維護自己負責的廁所、審核使用者的修改建議、回覆評論、發布公告，並查看轄下廁所的統計。

## 系統架構

| 層 | 技術 | 位置 |
|---|---|---|
| 前端 | React + Vite + Leaflet（OpenStreetMap） | `frontend/` |
| 後端 | FastAPI + psycopg 3（直接寫 SQL，不使用 ORM） | `backend/` |
| 關聯式資料庫 | PostgreSQL 16，18 張資料表 | `db/schema.sql` |
| NoSQL 資料庫 | MongoDB 7，儲存搜尋與瀏覽行為紀錄 | collection `toilet_logs.events` |

前後端分離，前端只透過 REST API（`docs/api.md`）與後端溝通。

## 安裝與執行

需要 Docker、Python 3.11 以上、Node.js 20 以上。

### 1. 啟動資料庫並還原備份

```bash
docker compose up -d

# PostgreSQL（120 萬筆評論等資料，還原約需一分鐘；還原後 VACUUM 讓索引達到最佳狀態）
gunzip -c db/backup/toilet.sql.gz | docker compose exec -T postgres psql -q -U toilet -d toilet
# 套用備份之後的 schema 變更（可以重複執行；內容見 docs/schema_changes.md）
docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U toilet -d toilet -f - < db/migrations/001_high_priority.sql
docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U toilet -d toilet -f - < db/migrations/002_medium_priority.sql
docker compose exec -T postgres psql -U toilet -d toilet -c "VACUUM ANALYZE"

# MongoDB
docker compose exec -T mongo mongorestore --archive --gzip --drop < db/backup/toilet_logs.archive.gz
```

PostgreSQL 對外使用 **5433** 埠、MongoDB 使用 **27018** 埠，避免與本機已安裝的 PostgreSQL、MongoDB 衝突（容器內仍是 5432、27017，所以 `docker compose exec` 的指令不受影響）。

### 2. 啟動後端

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000
```

連線設定的預設值與 `.env.example` 相同，不需要額外設定。API 文件：<http://localhost:8000/docs>。

### 3. 啟動前端

```bash
cd frontend
npm install
npm run dev                    # http://localhost:5173
npm run dev -- --port 5174     # 需要第二個前端時（展示併行控制）
```

## 示範帳號

密碼皆為 `password123`。

| 帳號 | 角色 |
|---|---|
| `user@demo.tw`、`user2@demo.tw` | 一般使用者 |
| `manager@demo.tw`、`manager3@demo.tw` | Manager，同屬「臺北大眾捷運股份有限公司」 |
| `manager2@demo.tw` | Manager，屬「臺北市停車管理工程處」 |

## 簡短教學

1. 開啟 <http://localhost:5173>，地圖預設在臺北車站，會列出周邊的廁所。可調整半徑，或用類別、設施、目前是否開放、最低評分篩選，也可以用關鍵字搜尋。
2. 點任一間廁所進入頁面，可看到開放時間、設施、評論與管理單位的回覆。
3. 以 `user@demo.tw` 登入後，可以評分評論、上傳照片、收藏、檢舉，或按「編輯」修正資訊。
   - 廁所**已有管理單位**時，修改會成為「建議」，等管理單位審核。
   - 廁所**尚未被認領**時，修改立即生效並留下紀錄，其他人可在「修改紀錄」還原。
4. 以 `manager@demo.tw` 登入，進入「Manager 專區」，可以審核建議、回覆評論、發布公告、查看統計。

### 展示併行控制

開兩個瀏覽器分頁（登入資訊存在 sessionStorage，兩個分頁可登入不同帳號）。
也可以另開一個前端（`npm run dev -- --port 5174`），兩個前端連同一個後端。

**資料同步**：廁所頁面、修改紀錄、Manager 的待審清單與轄下廁所清單每 4 秒在背景重新取得資料，一邊送出評論、認領或核准建議後，另一邊幾秒內就會看到，不需要重新整理。待審清單可暫停自動更新，供雙人審核展示；編輯表單不會自動更新（避免覆蓋輸入中的內容），衝突在送出時由版本號檢查發現。

| 情境 | 操作 | 預期結果 |
|---|---|---|
| 同時認領 | `manager@demo.tw` 與 `manager2@demo.tw` 開啟同一間未認領的廁所，都按「認領」 | 一方成功，另一方顯示「已被其他單位認領」 |
| 同時編輯 | 兩位使用者開啟同一間未認領廁所的編輯頁，先後送出 | 後送出者顯示「這間廁所剛被其他人修改過」 |
| 雙人審核同一筆建議 | `manager@demo.tw` 與 `manager3@demo.tw` 在「待審建議」各按「暫停自動更新」，選一筆沒有黃色資料衝突提示、且兩側編號相同的建議，再先後按核准 | 一方成功，另一方顯示「已被其他人處理」 |
| 檢舉達門檻 | 三個帳號檢舉同一則評論 | 第三筆送出後評論自動隱藏，畫面下方出現提示 |

未暫停時，一方完成後另一方的「認領」或「核准」按鈕約 4 秒內就會消失。待審清單暫停後，第二位管理員仍可對同一筆建議送出請求並看到 409 衝突；送出後該視窗會更新清單。這個操作展示重複審核被拒絕；`backend/tests/smoke.py` 另以兩個執行緒真正同時送出請求，驗證只有一方核准成功。

做法：認領靠 partial unique index；編輯靠 `toilet.version` 樂觀鎖（認領與解除管理也會讓版本號加 1，認領前載入的表單不能再直接修改）；審核與檢舉靠 `SELECT ... FOR UPDATE`，且每個操作都在單一 transaction 內完成。

## 資料

| 資料表 | 筆數 | 來源 |
|---|---|---|
| `toilet` | 約 49,000 | 45,961 筆為環境部「全國公廁建檔資料」，其餘為模擬使用者新增的店家廁所 |
| `district`、`toilet_category`、`managing_unit`、`toilet_management` | 367 / 10 / 約 9,560 / 約 46,300 | 由同一份官方資料整理而得 |
| `toilet_amenity` | 約 75,000 | 官方資料的廁所類型與尿布臺數量，加上模擬的使用者回報 |
| `opening_hours` | 約 325,000 | 官方資料沒有開放時間，依場所類別以規則產生 |
| `review` | 1,200,000 | 生成 |
| `user_account`、`favorite`、`photo`、`review_reply`、`toilet_revision`、`report`、`announcement` | 約 6 萬 / 25 萬 / 6 萬 / 4 萬 / 3.7 萬 / 2.2 萬 / 4,800 | 生成 |
| MongoDB `events` | 400,000 | 生成（搜尋 15 萬、瀏覽 25 萬） |

官方資料來源：[全國公廁建檔資料](https://data.gov.tw/dataset/30794)（環境部環境管理署，政府資料開放授權條款第 1 版）。

### 從頭重建資料（非必要）

備份檔就是用以下步驟產生的，亂數種子固定，結果可重現。

```bash
docker compose down -v && docker compose up -d
docker compose exec -T postgres psql -q -U toilet -d toilet < db/schema.sql
python3 -m venv .venv && .venv/bin/pip install -r db/seed/requirements.txt
.venv/bin/python db/seed/download_gov.py     # 重新下載官方資料（可略過，repo 已附 raw/toilets_moenv.csv）
.venv/bin/python db/seed/import_gov.py
.venv/bin/python db/seed/generate.py
```

要更大的資料量時，以 `SCALE` 等比例放大使用者、評論、照片與收藏的數量，例如 `SCALE=3 .venv/bin/python db/seed/generate.py` 會產生 360 萬筆評論（約需 3 分鐘、記憶體約 1.8 GB）。

## 分析與效能

| 檔案 | 內容 |
|---|---|
| `db/analytics.sql` | 五個分析查詢：行政區供給與品質、管理單位表現、近期評價下滑、建議處理效率、檢舉與內容品質 |
| `db/analytics_mongo.js` | MongoDB 分析：缺廁所熱點、篩選條件落空率、瀏覽量排行 |
| `db/index_experiment.sql` | 索引與 SQL 改寫的前後對比（`EXPLAIN ANALYZE`） |
| `docs/performance.md` | 上述實驗的結果整理 |

```bash
docker compose exec -T postgres psql -U toilet -d toilet -f - < db/analytics.sql
docker compose exec -T mongo mongosh --quiet toilet_logs < db/analytics_mongo.js
docker compose exec -T postgres psql -U toilet -d toilet -f - < db/index_experiment.sql
```

## 目錄

```
db/         schema、資料匯入與生成、分析查詢、索引實驗、備份檔
backend/    FastAPI 後端
frontend/   React 前端
docs/       API 規格、效能實驗結果、給報告用的 schema 修正清單
report/     書面報告（XeLaTeX）；ER diagram 與 schema diagram 由 figures/gen_er.py、gen_schema.py 產生
```
