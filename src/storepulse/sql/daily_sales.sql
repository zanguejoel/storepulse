-- Sales per day, in the store's time zone (an 11pm order counts on the day the customer placed it).
-- Test and cancelled orders are excluded. Net sales = subtotal (after discounts) minus refunds.
WITH orders AS (
    SELECT o.*,
           CAST(timezone($tz, o.created_at) AS DATE) AS local_day,
           row_number() OVER (PARTITION BY coalesce(o.customer_id, o.email) ORDER BY o.created_at) = 1 AS is_first_order
    FROM shopify_orders o
    WHERE NOT o.is_test AND o.cancelled_at IS NULL
),
days AS (
    SELECT CAST(d AS DATE) AS local_day
    FROM generate_series(CAST($start AS DATE), CAST($end AS DATE), INTERVAL 1 DAY) AS s(d)
)
SELECT d.local_day                                                               AS day,
       count(o.id)                                                               AS orders,
       coalesce(sum(o.subtotal + o.total_discounts), 0)                          AS gross_sales,
       coalesce(sum(o.total_discounts), 0)                                       AS discounts,
       coalesce(sum(o.total_refunded), 0)                                        AS refunds,
       coalesce(sum(o.subtotal - o.total_refunded), 0)                           AS net_sales,
       coalesce(sum(o.subtotal - o.total_refunded) FILTER (WHERE o.is_subscription), 0) AS subscription_sales,
       count(o.id) FILTER (WHERE o.is_first_order)                               AS new_customers,
       coalesce(round(sum(o.subtotal) / nullif(count(o.id), 0), 2), 0)          AS aov
FROM days d
LEFT JOIN orders o ON o.local_day = d.local_day
GROUP BY d.local_day
ORDER BY d.local_day
