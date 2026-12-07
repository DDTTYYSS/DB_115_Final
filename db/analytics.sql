-- 資料分析師的分析查詢（PostgreSQL）。MongoDB 的分析見 db/analytics_mongo.js。
--   docker compose exec -T postgres psql -U toilet -d toilet -f - < db/analytics.sql

-- ---------------------------------------------------------------------------
-- A1. 各行政區的廁所供給與品質：數量、無障礙比例、平均評分，以及在所屬縣市內的評分排名。
--     用途：找出「廁所少、無障礙比例低或評價差」的行政區，作為增設與稽查的優先順序。
-- ---------------------------------------------------------------------------
WITH toilet_stats AS (
    SELECT t.toilet_id, t.district_id,
           EXISTS (SELECT 1 FROM toilet_amenity ta
                   JOIN amenity a USING (amenity_id)
                   WHERE ta.toilet_id = t.toilet_id AND a.amenity_name = '無障礙設施'
                     AND ta.availability_status = 'Available') AS accessible
    FROM toilet t
    WHERE t.visibility_status = 'Public' AND t.operation_status <> 'PermanentlyClosed'
),
district_rating AS (
    SELECT t.district_id, avg(r.rating) AS avg_rating, count(*) AS review_count,
           avg((r.rating <= 2)::int) AS low_rating_ratio
    FROM review r
    JOIN toilet t USING (toilet_id)
    WHERE r.review_status = 'Active'
    GROUP BY t.district_id
)
SELECT d.city_name, d.district_name,
       count(*)                                         AS toilet_count,
       round(avg(s.accessible::int), 3)                 AS accessible_ratio,
       round(dr.avg_rating, 2)                          AS avg_rating,
       round(dr.low_rating_ratio, 3)                    AS low_rating_ratio,
       dr.review_count,
       rank() OVER (PARTITION BY d.city_name ORDER BY dr.avg_rating DESC NULLS LAST) AS rank_in_city
FROM toilet_stats s
JOIN district d USING (district_id)
LEFT JOIN district_rating dr USING (district_id)
GROUP BY d.district_id, d.city_name, d.district_name, dr.avg_rating, dr.low_rating_ratio, dr.review_count
ORDER BY accessible_ratio, avg_rating
LIMIT 30;

-- ---------------------------------------------------------------------------
-- A2. 管理單位表現：轄下廁所數、平均評分、低評分比例、對低評分評論的回覆率。
--     用途：找出評價差又不回應使用者的管理單位，作為輔導或考核依據。
-- ---------------------------------------------------------------------------
SELECT u.unit_name,
       count(DISTINCT m.toilet_id)                                            AS toilet_count,
       count(r.review_id)                                                     AS review_count,
       round(avg(r.rating), 2)                                                AS avg_rating,
       round(avg((r.rating <= 2)::int), 3)                                    AS low_rating_ratio,
       round(count(rp.reply_id) FILTER (WHERE r.rating <= 2)::numeric
             / nullif(count(*) FILTER (WHERE r.rating <= 2), 0), 3)           AS low_rating_reply_rate
FROM managing_unit u
JOIN toilet_management m ON m.unit_id = u.unit_id AND m.management_status = 'Active'
JOIN review r            ON r.toilet_id = m.toilet_id AND r.review_status = 'Active'
LEFT JOIN review_reply rp ON rp.review_id = r.review_id AND rp.reply_status = 'Active'
GROUP BY u.unit_id, u.unit_name
HAVING count(r.review_id) >= 500
ORDER BY low_rating_ratio DESC, low_rating_reply_rate
LIMIT 30;

-- ---------------------------------------------------------------------------
-- A3. 近期評價明顯下滑的廁所：比較近 90 天與更早之前的平均評分。
--     用途：及早發現清潔或設備出問題的廁所。（效能分析以這個查詢為對象，見 db/index_experiment.sql）
-- ---------------------------------------------------------------------------
SELECT t.toilet_id, t.toilet_name, d.city_name, d.district_name, u.unit_name,
       s.recent_count, round(s.recent_avg, 2) AS recent_avg,
       s.before_count, round(s.before_avg, 2) AS before_avg,
       round(s.recent_avg - s.before_avg, 2)  AS change
FROM (
    SELECT toilet_id,
           count(*)    FILTER (WHERE created_at >= now() - interval '90 days') AS recent_count,
           avg(rating) FILTER (WHERE created_at >= now() - interval '90 days') AS recent_avg,
           count(*)    FILTER (WHERE created_at <  now() - interval '90 days') AS before_count,
           avg(rating) FILTER (WHERE created_at <  now() - interval '90 days') AS before_avg
    FROM review
    WHERE review_status = 'Active'
    GROUP BY toilet_id
) s
JOIN toilet t   USING (toilet_id)
JOIN district d USING (district_id)
LEFT JOIN toilet_management m ON m.toilet_id = t.toilet_id AND m.management_status = 'Active'
LEFT JOIN managing_unit u     ON u.unit_id = m.unit_id
WHERE s.recent_count >= 10 AND s.before_count >= 30
  AND s.recent_avg - s.before_avg <= -0.8
ORDER BY change, s.recent_count DESC
LIMIT 30;

-- ---------------------------------------------------------------------------
-- A4. 編輯建議的處理效率：各管理單位的核准率、處理時間中位數、目前積壓件數。
--     用途：評估「使用者回報 → 管理單位審核」這個流程是否順暢，找出積壓的單位。
-- ---------------------------------------------------------------------------
SELECT u.unit_name,
       count(*)                                                              AS suggestions,
       count(*) FILTER (WHERE v.revision_status = 'Pending')                 AS pending,
       round(count(*) FILTER (WHERE v.revision_status = 'Applied')::numeric
             / nullif(count(*) FILTER (WHERE v.revision_status <> 'Pending'), 0), 3) AS approval_rate,
       round((percentile_cont(0.5) WITHIN GROUP (
                 ORDER BY extract(epoch FROM v.reviewed_at - v.submitted_at) / 3600)
              FILTER (WHERE v.reviewed_at IS NOT NULL))::numeric, 1)         AS median_hours,
       round(extract(epoch FROM now() - min(v.submitted_at)
                     FILTER (WHERE v.revision_status = 'Pending')) / 86400)  AS oldest_pending_days
FROM toilet_revision v
JOIN toilet_management m ON m.toilet_id = v.toilet_id AND m.management_status = 'Active'
JOIN managing_unit u     ON u.unit_id = m.unit_id
WHERE v.revision_type = 'UserSuggestion'
GROUP BY u.unit_id, u.unit_name
HAVING count(*) >= 30
ORDER BY median_hours DESC NULLS FIRST
LIMIT 30;

-- ---------------------------------------------------------------------------
-- A5. 內容品質與檢舉：各場所類別每千則評論被檢舉幾次、其中多少最後被隱藏。
--     用途：判斷哪類場所的內容爭議多，檢舉門檻（目前 3 筆自動隱藏）是否需要調整。
-- ---------------------------------------------------------------------------
SELECT c.category_name,
       count(DISTINCT r.review_id)                                           AS reviews,
       count(rp.report_id)                                                   AS reports,
       round(1000.0 * count(rp.report_id) / count(DISTINCT r.review_id), 2)  AS reports_per_1000_reviews,
       count(DISTINCT r.review_id) FILTER (WHERE r.review_status = 'Hidden') AS hidden_reviews
FROM review r
JOIN toilet t          USING (toilet_id)
JOIN toilet_category c USING (category_id)
LEFT JOIN report rp    ON rp.review_id = r.review_id
GROUP BY c.category_id, c.category_name
ORDER BY reports_per_1000_reviews DESC;
