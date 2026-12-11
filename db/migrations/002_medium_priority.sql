-- 002：關鍵字搜尋的「台／臺」正規化。
-- 用於已套用 001 的既有資料庫（新建的資料庫直接用 db/schema.sql 即可，已包含這些變更）。
-- 可以重複執行：函式用 CREATE OR REPLACE，索引用 IF NOT EXISTS / IF EXISTS。
--
--   docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U toilet -d toilet -f - < db/migrations/002_medium_priority.sql
--
-- 官方資料寫「臺」（臺北車站），使用者多半輸入「台」。查詢與索引使用同一個 IMMUTABLE 函式，
-- 把名稱與地址接成一個字串並把「台」換成「臺」；後端把關鍵字做同樣的替換後再比對。
-- 用運算式索引而不新增欄位，資料表結構不變。chr(31)（Unit Separator）是分隔字元，
-- 避免關鍵字跨越名稱與地址的交界而誤配。
\set ON_ERROR_STOP on

BEGIN;

CREATE OR REPLACE FUNCTION toilet_search_text(name text, address text)
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$ SELECT replace(name || chr(31) || address, '台', '臺') $$;

-- 先建新索引再刪舊索引，同一個 transaction 內完成，搜尋不會有沒有索引的空窗
CREATE INDEX IF NOT EXISTS idx_toilet_search_trgm
    ON toilet USING gin (toilet_search_text(toilet_name, address) gin_trgm_ops);
DROP INDEX IF EXISTS idx_toilet_name_trgm;
DROP INDEX IF EXISTS idx_toilet_address_trgm;

COMMIT;

-- 運算式索引要 ANALYZE 後 planner 才有該運算式的統計資料
ANALYZE toilet;
