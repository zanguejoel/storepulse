from datetime import date
from decimal import Decimal

import pytest

from storepulse.reports import run_report
from tests.conftest import TZ, charge, event, order, subscription


def by_day(table):
    return {row["day"]: row for row in table.records()}


def test_daily_sales_uses_store_local_days_and_excludes_noise(wh):
    wh.upsert_orders(
        [
            order("1", "2026-06-10T16:00", subtotal="100.00", total_discounts=Decimal("10.00"), customer_id="c1"),
            # 02:30 UTC on the 11th is 22:30 on the 10th in Toronto: it belongs to the 10th.
            order("2", "2026-06-11T02:30", subtotal="50.00", is_subscription=True, customer_id="c2"),
            order("3", "2026-06-11T15:00", subtotal="40.00", total_refunded=Decimal("40.00"), customer_id="c1"),
            order("4", "2026-06-11T15:00", subtotal="999.00", is_test=True),
            order("5", "2026-06-11T15:00", subtotal="500.00", cancelled_at="2026-06-11T16:00"),
        ]
    )

    days = by_day(run_report(wh.con, "daily_sales", tz=TZ, start=date(2026, 6, 10), end=date(2026, 6, 12)))

    june10, june11, june12 = days[date(2026, 6, 10)], days[date(2026, 6, 11)], days[date(2026, 6, 12)]
    assert (june10["orders"], june10["net_sales"], june10["gross_sales"]) == (2, Decimal("150.00"), Decimal("160.00"))
    assert june10["subscription_sales"] == Decimal("50.00")
    assert june10["new_customers"] == 2
    assert june10["aov"] == Decimal("75.00")
    assert (june11["orders"], june11["refunds"], june11["net_sales"]) == (1, Decimal("40.00"), Decimal("0.00"))
    assert june11["new_customers"] == 0  # c1 is a returning customer
    assert june12["orders"] == 0  # empty days still appear


def test_mrr_normalises_billing_intervals_and_computes_churn(wh):
    wh.upsert_subscriptions(
        [
            subscription("A", "2026-01-05T12:00", price="30.00"),
            subscription("B", "2026-01-10T12:00", ended="2026-03-15T12:00", price="60.00", frequency=2),  # 30/month
            subscription("C", "2026-02-01T12:00", price="20.00", unit="week", frequency=4),  # 20 x 52/12/4
        ]
    )

    months = {r["month"]: r for r in run_report(wh.con, "mrr", tz=TZ, start=date(2026, 1, 1), end=date(2026, 4, 30)).records()}

    assert months[date(2026, 1, 1)]["mrr"] == pytest.approx(60.00)
    assert months[date(2026, 2, 1)]["mrr"] == pytest.approx(81.67)
    assert months[date(2026, 3, 1)]["mrr"] == pytest.approx(51.67)
    assert months[date(2026, 3, 1)]["mrr_change"] == pytest.approx(-30.00)
    assert months[date(2026, 3, 1)]["churn_rate_pct"] == pytest.approx(33.33)
    assert months[date(2026, 1, 1)]["new_subscriptions"] == 2
    assert months[date(2026, 4, 1)]["active_subscriptions"] == 2


def test_cohort_retention_only_shows_checkpoints_that_have_happened(wh):
    wh.upsert_subscriptions(
        [
            subscription("1", "2026-01-03T12:00"),
            subscription("2", "2026-01-09T12:00"),
            subscription("3", "2026-01-20T12:00"),
            subscription("4", "2026-01-25T12:00", ended="2026-02-10T12:00"),
        ]
    )

    rows = run_report(wh.con, "cohort_retention", tz=TZ, start=date(2026, 1, 1), end=date(2026, 3, 15)).records()

    assert [(r["months_since"], r["retention_pct"]) for r in rows] == [(1, 100.0), (2, 75.0)]
    assert rows[0]["cohort_size"] == 4


def test_revenue_by_system_shows_each_platforms_view(wh):
    wh.upsert_orders([order("1", "2026-06-10T16:00", is_subscription=True), order("2", "2026-06-10T17:00")])
    wh.upsert_charges([charge("c1", "1", "38.89", "2026-06-10T16:00")])
    wh.upsert_events([event("e1", "1", "33.90", "2026-06-10T16:01")])

    row = run_report(wh.con, "revenue_by_system", tz=TZ, start=date(2026, 6, 10), end=date(2026, 6, 10)).records()[0]

    assert (row["shopify_orders"], row["klaviyo_orders"]) == (2, 1)
    assert row["klaviyo_gap"] == Decimal("-33.90")
    assert row["recharge_gap"] == Decimal("4.99")


def test_product_performance_by_sku(wh):
    wh.upsert_orders([order("1", "2026-06-10T16:00", is_subscription=True), order("2", "2026-06-11T16:00")])

    [row] = run_report(wh.con, "product_performance", tz=TZ, start=date(2026, 6, 1), end=date(2026, 6, 30)).records()

    assert (row["sku"], row["units"], row["revenue"], row["subscription_share_pct"]) == ("SKU-A", 2, Decimal("60.00"), 50.0)


def test_unknown_report_lists_the_options(wh):
    with pytest.raises(KeyError, match="daily_sales"):
        run_report(wh.con, "weekly_magic")
