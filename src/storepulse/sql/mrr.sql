-- Monthly recurring revenue at each month end, plus subscriber movement and churn.
-- Every plan is normalised to a monthly amount: a plan billed every 2 months counts half its
-- price per month, a 4-weekly plan counts price x 52 / 12 / 4.
WITH months AS (
    SELECT CAST(m AS DATE)                      AS month_start,
           CAST(m + INTERVAL 1 MONTH AS DATE)   AS next_month
    FROM generate_series(date_trunc('month', CAST($start AS DATE)),
                         date_trunc('month', CAST($end AS DATE)),
                         INTERVAL 1 MONTH) AS s(m)
),
subs AS (
    SELECT timezone($tz, created_at) AS started,
           timezone($tz, ended_at)   AS ended,
           price * quantity / interval_frequency * CASE interval_unit
               WHEN 'day'  THEN 365.0 / 12
               WHEN 'week' THEN 52.0 / 12
               ELSE 1
           END AS monthly_value
    FROM recharge_subscriptions
),
by_month AS (
    SELECT m.month_start,
           count(s.started) FILTER (WHERE s.ended IS NULL OR s.ended >= m.next_month)            AS active_subscriptions,
           coalesce(sum(s.monthly_value) FILTER (WHERE s.ended IS NULL OR s.ended >= m.next_month), 0) AS mrr,
           count(s.started) FILTER (WHERE s.started >= m.month_start)                              AS new_subscriptions,
           count(s.started) FILTER (WHERE s.ended >= m.month_start AND s.ended < m.next_month)    AS cancelled_subscriptions,
           count(s.started) FILTER (WHERE s.started < m.month_start
                                      AND (s.ended IS NULL OR s.ended >= m.month_start))         AS active_at_start,
           count(s.started) FILTER (WHERE s.started < m.month_start
                                      AND s.ended >= m.month_start AND s.ended < m.next_month)   AS churned_from_start
    FROM months m
    LEFT JOIN subs s ON s.started < m.next_month
    GROUP BY m.month_start
)
SELECT month_start                                                        AS month,
       active_subscriptions,
       round(mrr, 2)                                                      AS mrr,
       round(mrr - lag(mrr) OVER (ORDER BY month_start), 2)               AS mrr_change,
       new_subscriptions,
       cancelled_subscriptions,
       round(100.0 * churned_from_start / nullif(active_at_start, 0), 2)  AS churn_rate_pct
FROM by_month
ORDER BY month_start
