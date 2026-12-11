-- 001：檢舉索引欄位對調、公告索引、把「由後端保證」的限制搬進資料庫、全天開放改為 00:00–24:00。
-- 用於由 db/backup/toilet.sql.gz 還原的既有資料庫（新建的資料庫直接用 db/schema.sql 即可，已包含這些變更）。
-- 可以重複執行：索引以 IF EXISTS / IF NOT EXISTS 處理，constraint 先檢查是否已存在。
--
--   docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U toilet -d toilet -f - < db/migrations/001_high_priority.sql
--
-- 不包在單一 transaction 中：CHECK 先以 NOT VALID 加入（只鎖一瞬間，之後的寫入立即受檢查），
-- 再以 VALIDATE 檢查既有資料。VALIDATE 失敗時會停在那一步，constraint 保持 NOT VALID，
-- 請查出違反的資料後處理，再重新執行本檔。
\set ON_ERROR_STOP on

-- ================================================================ 1. report 的索引
-- (reported_by, 目標) 改為 (目標, reported_by)：唯一性不變，同一個索引也能用來計算某目標的檢舉數。
-- 舊定義才重建，重複執行時不會再重建。在同一個 transaction 內 DROP 與 CREATE，唯一性不會有空窗。
BEGIN;
DO $$
DECLARE target text;
BEGIN
    FOREACH target IN ARRAY ARRAY['toilet', 'review', 'photo', 'reply', 'announcement'] LOOP
        IF EXISTS (SELECT 1 FROM pg_indexes
                   WHERE schemaname = 'public' AND indexname = 'uq_report_' || target
                     AND indexdef LIKE '%(reported_by, %') THEN
            EXECUTE format('DROP INDEX uq_report_%s', target);
        END IF;
    END LOOP;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_report_toilet       ON report (toilet_id, reported_by)       WHERE toilet_id       IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_report_review       ON report (review_id, reported_by)       WHERE review_id       IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_report_photo        ON report (photo_id, reported_by)        WHERE photo_id        IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_report_reply        ON report (reply_id, reported_by)        WHERE reply_id        IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_report_announcement ON report (announcement_id, reported_by) WHERE announcement_id IS NOT NULL;
-- 已被上面的索引取代
DROP INDEX IF EXISTS idx_report_target_toilet;
DROP INDEX IF EXISTS idx_report_target_review;
DROP INDEX IF EXISTS idx_report_target_photo;
CREATE INDEX IF NOT EXISTS idx_report_reporter ON report (reported_by);
COMMIT;

-- ================================================================ 2. 公告索引改為非 partial
-- Manager 的公告列表要列出所有狀態，舊的 partial index（只含 Published）用不到。
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_indexes
               WHERE schemaname = 'public' AND indexname = 'idx_announcement_toilet'
                 AND indexdef LIKE '%WHERE%') THEN
        DROP INDEX idx_announcement_toilet;
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_announcement_toilet ON announcement (toilet_id, announcement_id DESC);

-- ================================================================ 3. CHECK constraints
-- 舊的單向限制 (status = 'Draft' OR published_at IS NOT NULL) 由雙向的 ck_announcement_published_pair 取代；
-- 失效時間的限制改名為 ck_announcement_expires，與 schema.sql 一致。
-- 舊 constraint 是自動命名的，依定義而不是名稱找出來。
DO $$
DECLARE c record;
BEGIN
    FOR c IN SELECT conname, pg_get_constraintdef(oid) AS def
             FROM pg_constraint
             WHERE conrelid = 'announcement'::regclass AND contype = 'c'
               AND conname NOT LIKE 'ck\_%' LOOP
        IF c.def LIKE '%''Draft''::text) OR (published_at IS NOT NULL)%' THEN
            EXECUTE format('ALTER TABLE announcement DROP CONSTRAINT %I', c.conname);
        ELSIF c.def LIKE '%expires_at > published_at%' THEN
            EXECUTE format('ALTER TABLE announcement RENAME CONSTRAINT %I TO ck_announcement_expires', c.conname);
        END IF;
    END LOOP;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid = 'announcement'::regclass AND conname = 'ck_announcement_published_pair') THEN
        ALTER TABLE announcement ADD CONSTRAINT ck_announcement_published_pair
            CHECK ((announcement_status = 'Draft') = (published_at IS NULL)) NOT VALID;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid = 'toilet_revision'::regclass AND conname = 'ck_revision_review_pair') THEN
        ALTER TABLE toilet_revision ADD CONSTRAINT ck_revision_review_pair
            CHECK ((reviewed_by IS NULL) = (reviewed_at IS NULL)) NOT VALID;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid = 'toilet_revision'::regclass AND conname = 'ck_revision_reviewer') THEN
        ALTER TABLE toilet_revision ADD CONSTRAINT ck_revision_reviewer CHECK (
            CASE WHEN revision_type = 'UserSuggestion'
                 THEN (revision_status = 'Pending') = (reviewed_by IS NULL)
                 ELSE reviewed_by IS NULL END) NOT VALID;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid = 'toilet'::regclass AND conname = 'ck_toilet_source') THEN
        ALTER TABLE toilet ADD CONSTRAINT ck_toilet_source
            CHECK (num_nonnulls(official_no, created_by) = 1) NOT VALID;
    END IF;
END $$;

-- 檢查既有資料（已經 valid 時不做任何事）。失敗時 ON_ERROR_STOP 會在此停下。
ALTER TABLE announcement    VALIDATE CONSTRAINT ck_announcement_published_pair;
ALTER TABLE toilet_revision VALIDATE CONSTRAINT ck_revision_review_pair;
ALTER TABLE toilet_revision VALIDATE CONSTRAINT ck_revision_reviewer;
ALTER TABLE toilet          VALIDATE CONSTRAINT ck_toilet_source;

-- ================================================================ 4. 全天開放 00:00–23:59 改為 00:00–24:00
-- 時段改為半開區間 [open_time, close_time)。原本以 23:59 表示「到午夜」，一律改成 24:00。
-- toilet_revision_item 中的歷史值（如 '00:00-23:59'）不改：那是當時的紀錄，還原時仍可被接受。
UPDATE opening_hours SET close_time = '24:00' WHERE close_time = '23:59';

-- 同一間廁所同一天的時段不可重疊。EXCLUDE 不支援 NOT VALID，先自己檢查，有重疊就停下並列出樣本。
CREATE EXTENSION IF NOT EXISTS btree_gist;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'timerange') THEN
        CREATE TYPE timerange AS RANGE (subtype = time);
    END IF;
END $$;
DO $$
DECLARE n bigint; sample text;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid = 'opening_hours'::regclass AND conname = 'ex_opening_hours_overlap') THEN
        RETURN;
    END IF;
    CREATE TEMP TABLE overlap ON COMMIT DROP AS
    SELECT a.toilet_id, a.weekday, a.period_no AS p1, b.period_no AS p2
    FROM opening_hours a JOIN opening_hours b
      ON a.toilet_id = b.toilet_id AND a.weekday = b.weekday AND a.period_no < b.period_no
     AND a.open_time < b.close_time AND b.open_time < a.close_time;
    SELECT count(*) INTO n FROM overlap;
    IF n > 0 THEN
        SELECT string_agg(format('(toilet %s, 星期%s, 時段 %s 與 %s)', toilet_id, weekday, p1, p2), ', ')
          INTO sample FROM (SELECT * FROM overlap ORDER BY 1, 2, 3 LIMIT 10) s;
        RAISE EXCEPTION 'opening_hours 有 % 組重疊的時段（最多列 10 組）：%', n, sample;
    END IF;
    ALTER TABLE opening_hours ADD CONSTRAINT ex_opening_hours_overlap EXCLUDE USING gist (
        toilet_id WITH =, weekday WITH =, timerange(open_time, close_time, '[)') WITH &&);
END $$;

ANALYZE report;
ANALYZE announcement;
ANALYZE opening_hours;
