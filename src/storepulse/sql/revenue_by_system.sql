-- The same days, as each system reports them. A non-zero gap is what the reconciliation
-- checks explain line by line.
WITH days AS (
    SELECT CAST(d AS DATE) AS day
    FROM generate_series(CAST($start AS DATE), CAST($end AS DATE), INTERVAL 1 DAY) AS s(d)
),
shopify AS (
    SELECT CAST(timezone($tz, created_at) AS DATE)                AS day,
           count(*)                                                AS orders,
           sum(total_price)                                        AS revenue,
           sum(total_price) FILTER (WHERE is_subscription)         AS subscription_revenue
    FROM shopify_orders
    WHERE NOT is_test AND cancelled_at IS NULL
    GROUP BY 1
),
recharge AS (
    SELECT CAST(timezone($tz, processed_at) AS DATE) AS day, sum(total_price) AS revenue
    FROM recharge_charges
    WHERE status = 'success'
    GROUP BY 1
),
klaviyo AS (
    SELECT CAST(timezone($tz, occurred_at) AS DATE) AS day, count(DISTINCT order_id) AS orders, sum(value) AS revenue
    FROM klaviyo_events
    GROUP BY 1
)
SELECT d.day,
       coalesce(s.orders, 0)                                          AS shopify_orders,
       coalesce(k.orders, 0)                                          AS klaviyo_orders,
       coalesce(s.revenue, 0)                                         AS shopify_revenue,
       coalesce(k.revenue, 0)                                         AS klaviyo_revenue,
       coalesce(k.revenue, 0) - coalesce(s.revenue, 0)                AS klaviyo_gap,
       coalesce(s.subscription_revenue, 0)                            AS shopify_subscription_revenue,
       coalesce(r.revenue, 0)                                         AS recharge_revenue,
       coalesce(r.revenue, 0) - coalesce(s.subscription_revenue, 0)   AS recharge_gap
FROM days d
LEFT JOIN shopify  s ON s.day = d.day
LEFT JOIN recharge r ON r.day = d.day
LEFT JOIN klaviyo  k ON k.day = d.day
ORDER BY d.day
