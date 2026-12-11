-- 索引與查詢優化實驗。每個實驗在 transaction 內 DROP INDEX → EXPLAIN ANALYZE → ROLLBACK，
-- PostgreSQL 的 DDL 可以回滾，所以跑完索引都還在，不需要重建。
--   docker compose exec -T postgres psql -U toilet -d toilet -f - < db/index_experiment.sql
\pset pager off
\timing off
SET max_parallel_workers_per_gather = 0;   -- 關閉平行查詢，讓前後對比只反映索引的差異

-- 參數：臺北車站周邊 1 公里
\set lat 25.0478
\set lng 121.5170
\set dlat 0.009
\set dlng 0.0099

-- 批次匯入後要先 VACUUM：建立 visibility map（Index-Only Scan 才不用回表）、合併 GIN 的 pending list
VACUUM ANALYZE;
-- 先各跑一次把資料載入 buffer，避免第一個實驗吃到冷啟動
SELECT count(*), sum(rating) FROM review \gset warm_
SELECT count(*) FROM toilet \gset warm_

-- =====================================================================
\echo '===== E1 附近搜尋 + 平均評分（使用者最常用的查詢）====='
-- =====================================================================
PREPARE nearby AS
SELECT t.toilet_id, t.toilet_name, s.avg_rating, s.review_count,
       2 * 6371000 * asin(sqrt(
           sin(radians(t.latitude - $1) / 2) ^ 2
           + cos(radians($1)) * cos(radians(t.latitude)) * sin(radians(t.longitude - $2) / 2) ^ 2)) AS distance_m
FROM toilet t
LEFT JOIN LATERAL (
    SELECT avg(r.rating) AS avg_rating, count(*) AS review_count
    FROM review r
    WHERE r.toilet_id = t.toilet_id AND r.review_status = 'Active'
) s ON true
WHERE t.latitude  BETWEEN $1 - $3 AND $1 + $3
  AND t.longitude BETWEEN $2 - $4 AND $2 + $4
  AND t.visibility_status = 'Public'
ORDER BY distance_m
LIMIT 100;

\echo '--- E1-a 全部索引'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE nearby(:lat, :lng, :dlat, :dlng);

\echo '--- E1-b 沒有 covering index idx_review_toilet_rating（退回一般索引 + 回表）'
BEGIN;
DROP INDEX idx_review_toilet_rating;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE nearby(:lat, :lng, :dlat, :dlng);
ROLLBACK;

\echo '--- E1-c review 上完全沒有 toilet_id 開頭的索引'
BEGIN;
DROP INDEX idx_review_toilet_rating;
DROP INDEX idx_review_toilet_created;
ALTER TABLE review DROP CONSTRAINT review_toilet_id_account_id_key;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE nearby(:lat, :lng, :dlat, :dlng);
ROLLBACK;

\echo '--- E1-d 沒有 idx_toilet_geo（bounding box 改為循序掃描）'
BEGIN;
DROP INDEX idx_toilet_geo;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE nearby(:lat, :lng, :dlat, :dlng);
ROLLBACK;
DEALLOCATE nearby;

-- =====================================================================
\echo '===== E2 關鍵字搜尋（trigram GIN index，運算式為 toilet_search_text）====='
-- =====================================================================
-- 後端的條件是 toilet_search_text(name, address) ILIKE search_pattern(q)；
-- search_pattern 會把「台」換成「臺」，所以「台北車站」與「臺北車站」送進資料庫的 pattern 相同。
\echo '--- E2-a 四個字的關鍵字，有 trigram index'
EXPLAIN (ANALYZE, COSTS OFF)
SELECT toilet_id FROM toilet WHERE toilet_search_text(toilet_name, address) ILIKE '%臺北車站%';

\echo '--- E2-b 同一查詢，沒有 trigram index'
BEGIN;
DROP INDEX idx_toilet_search_trgm;
EXPLAIN (ANALYZE, COSTS OFF)
SELECT toilet_id FROM toilet WHERE toilet_search_text(toilet_name, address) ILIKE '%臺北車站%';
ROLLBACK;

\echo '--- E2-c 兩個字的關鍵字：湊不出 trigram，索引幫不上忙，planner 選循序掃描'
EXPLAIN (ANALYZE, COSTS OFF)
SELECT toilet_id FROM toilet WHERE toilet_search_text(toilet_name, address) ILIKE '%捷運%';

-- =====================================================================
\echo '===== E3 分析查詢 A3（近期評價下滑）：兩種 SQL 寫法 ====='
-- =====================================================================
\echo '--- E3-a 直覺寫法：每間廁所四個相關子查詢'
EXPLAIN (ANALYZE, COSTS OFF)
SELECT * FROM (
    SELECT t.toilet_id,
           (SELECT count(*)    FROM review r WHERE r.toilet_id = t.toilet_id AND r.review_status = 'Active'
                                              AND r.created_at >= now() - interval '90 days') AS recent_count,
           (SELECT avg(rating) FROM review r WHERE r.toilet_id = t.toilet_id AND r.review_status = 'Active'
                                              AND r.created_at >= now() - interval '90 days') AS recent_avg,
           (SELECT count(*)    FROM review r WHERE r.toilet_id = t.toilet_id AND r.review_status = 'Active'
                                              AND r.created_at <  now() - interval '90 days') AS before_count,
           (SELECT avg(rating) FROM review r WHERE r.toilet_id = t.toilet_id AND r.review_status = 'Active'
                                              AND r.created_at <  now() - interval '90 days') AS before_avg
    FROM toilet t
) s
WHERE recent_count >= 10 AND before_count >= 30 AND recent_avg - before_avg <= -0.8;

\echo '--- E3-b 改寫：review 只掃一次，用 FILTER 同時算四個彙總'
EXPLAIN (ANALYZE, COSTS OFF)
SELECT * FROM (
    SELECT toilet_id,
           count(*)    FILTER (WHERE created_at >= now() - interval '90 days') AS recent_count,
           avg(rating) FILTER (WHERE created_at >= now() - interval '90 days') AS recent_avg,
           count(*)    FILTER (WHERE created_at <  now() - interval '90 days') AS before_count,
           avg(rating) FILTER (WHERE created_at <  now() - interval '90 days') AS before_avg
    FROM review
    WHERE review_status = 'Active'
    GROUP BY toilet_id
) s
WHERE recent_count >= 10 AND before_count >= 30 AND recent_avg - before_avg <= -0.8;

-- =====================================================================
\echo '===== E4 Manager 統計（單一管理單位轄下廁所的評分彙總）====='
-- =====================================================================
SELECT unit_id AS uid FROM managing_unit WHERE unit_name = '臺北大眾捷運股份有限公司' \gset
PREPARE unit_stats AS
SELECT t.toilet_id, t.toilet_name, avg(r.rating) AS avg_rating, count(r.review_id) AS review_count,
       avg((r.rating <= 2)::int) AS low_rating_ratio
FROM toilet_management m
JOIN toilet t ON t.toilet_id = m.toilet_id
LEFT JOIN review r ON r.toilet_id = t.toilet_id AND r.review_status = 'Active'
WHERE m.unit_id = $1 AND m.management_status = 'Active'
GROUP BY t.toilet_id, t.toilet_name
ORDER BY avg_rating NULLS LAST
LIMIT 50;

\echo '--- E4-a 全部索引'
EXPLAIN (ANALYZE, COSTS OFF) EXECUTE unit_stats(:uid);

\echo '--- E4-b 沒有 idx_management_unit 與 review 的 toilet_id 索引'
BEGIN;
DROP INDEX idx_management_unit;
DROP INDEX idx_review_toilet_rating;
DROP INDEX idx_review_toilet_created;
ALTER TABLE review DROP CONSTRAINT review_toilet_id_account_id_key;
EXPLAIN (ANALYZE, COSTS OFF) EXECUTE unit_stats(:uid);
ROLLBACK;
