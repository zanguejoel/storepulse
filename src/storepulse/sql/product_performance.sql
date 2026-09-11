-- What sold, by SKU, between two store-local dates (inclusive).
SELECT li.sku,
       any_value(li.title)                                                                   AS product,
       sum(li.quantity)                                                                      AS units,
       round(sum(li.unit_price * li.quantity - li.total_discount), 2)                        AS revenue,
       round(100.0 * coalesce(sum(li.quantity) FILTER (WHERE o.is_subscription), 0) / nullif(sum(li.quantity), 0), 1) AS subscription_share_pct,
       count(DISTINCT o.id)                                                                  AS orders,
       count(DISTINCT o.id) FILTER (WHERE o.total_refunded > 0)                              AS refunded_orders
FROM shopify_line_items li
JOIN shopify_orders o ON o.id = li.order_id
WHERE NOT o.is_test
  AND o.cancelled_at IS NULL
  AND o.created_at >= timezone($tz, CAST($start AS TIMESTAMP))
  AND o.created_at <  timezone($tz, CAST($end AS TIMESTAMP) + INTERVAL 1 DAY)
GROUP BY li.sku
ORDER BY revenue DESC
