-- Of the people who subscribed in a given month, what share were still subscribed
-- 1, 2, 3 ... 12 months later? Only checkpoints that have already happened are shown.
WITH subs AS (
    SELECT CAST(date_trunc('month', timezone($tz, created_at)) AS DATE) AS cohort,
           timezone($tz, ended_at)                                       AS ended
    FROM recharge_subscriptions
    WHERE timezone($tz, created_at) >= date_trunc('month', CAST($start AS DATE))
),
checkpoints AS (
    SELECT s.cohort,
           o.range                                           AS months_since,
           s.ended,
           s.cohort + to_months(CAST(o.range AS INTEGER))    AS checkpoint
    FROM subs s
    CROSS JOIN range(1, 13) AS o
)
SELECT cohort,
       months_since,
       count(*)                                                                         AS cohort_size,
       count(*) FILTER (WHERE ended IS NULL OR ended >= checkpoint)                     AS still_active,
       round(100.0 * count(*) FILTER (WHERE ended IS NULL OR ended >= checkpoint) / count(*), 1) AS retention_pct
FROM checkpoints
WHERE checkpoint <= CAST($end AS DATE)
GROUP BY cohort, months_since
ORDER BY cohort, months_since
