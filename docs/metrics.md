# What each number means

Every figure StorePulse shows is defined here in plain English, with a link to the SQL
that calculates it. Where a definition could reasonably be done another way, the choice
is spelled out.

**Two rules apply everywhere:**

- **Days are store-local.** A "day" runs midnight to midnight in the store's time zone
  (`STORE_TIMEZONE`, default America/Toronto), not UTC.
- **Test and cancelled orders are excluded** from sales figures.

## Sales: [`daily_sales.sql`](../src/storepulse/sql/daily_sales.sql)

| Metric | Definition |
| --- | --- |
| **Orders** | Number of orders placed that day. |
| **Gross sales** | Product prices before discounts. |
| **Discounts** | Discount codes and automatic discounts. |
| **Refunds** | Money refunded on orders placed that day. Counted against the day of the *order*, not the day of the refund, so a day's numbers can go down later. |
| **Net sales** | Gross sales − discounts − refunds. Excludes tax and shipping, which aren't revenue. |
| **Subscription sales** | The part of net sales from subscription orders (created by Recharge). |
| **New customers** | Customers whose first-ever order was that day. |
| **Average order value (AOV)** | Product revenue after discounts ÷ orders. |

The dashboard's 30-day figures cover the last 30 complete days, ending yesterday. The
change percentage compares them with the 30 days before.

## Subscriptions: [`mrr.sql`](../src/storepulse/sql/mrr.sql)

| Metric | Definition |
| --- | --- |
| **Active subscriptions** | Subscriptions started before the end of the month and not cancelled by then. |
| **MRR (monthly recurring revenue)** | What active subscriptions bill per month, before tax. Plans on other schedules are converted to a monthly amount. |
| **New subscriptions** | Started during the month. |
| **Cancelled subscriptions** | Ended during the month. |
| **Churn rate** | Of subscriptions active on the 1st of the month, the share that ended during it. New subscribers who cancel in the same month don't count, so the rate isn't distorted by signup spikes. |

How plans are converted to a monthly amount:

| Plan | Monthly amount |
| --- | --- |
| $50 every 2 months | $25 |
| $20 every 4 weeks | $20 × 52 ÷ 12 ÷ 4 = $21.67 |

Subscriptions that **expired** (for example a finished prepaid plan) have no cancellation
date in Recharge. StorePulse treats their last update as the end date. Otherwise they would
count as active forever and overstate MRR.

## Retention: [`cohort_retention.sql`](../src/storepulse/sql/cohort_retention.sql)

Customers are grouped by the month they subscribed (their "cohort"). The table shows
what share of each group was still subscribed 1, 2, 3 … months later, counted on the 1st
of each later month. Months that haven't happened yet are left blank, not shown as zero.

## Products: [`product_performance.sql`](../src/storepulse/sql/product_performance.sql)

| Metric | Definition |
| --- | --- |
| **Units** | Items sold. |
| **Revenue** | Price × quantity − discounts on that line. |
| **On subscription** | Share of units sold through subscription orders. |
| **Refunded orders** | Orders containing the product that had any refund. |

## Cross-system view: [`revenue_by_system.sql`](../src/storepulse/sql/revenue_by_system.sql)

Revenue for each day as Shopify, Recharge and Klaviyo each report it. These are order
*totals*, including tax and shipping, because that's what Recharge and Klaviyo record. The
two gap columns are what the reconciliation checks explain line by line
(see the [runbook](runbook.md)).
