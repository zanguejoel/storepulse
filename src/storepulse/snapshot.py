"""Everything the dashboard, the Google Sheet and the daily digest show, computed once."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from storepulse.reconcile import Reconciliation, reconcile
from storepulse.reports import Table, run_report


@dataclass(frozen=True)
class Metric:
    metric: str
    label: str
    value: Any
    previous: Any = None
    change_pct: float | None = None
    format: str = "count"  # money / count / percent / text


@dataclass
class Snapshot:
    as_of: datetime
    day: date  # last complete day in the store's time zone
    timezone: str
    metrics: list[Metric]
    tables: dict[str, Table]
    reconciliation: Reconciliation
    demo: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def metric(self, key: str) -> Metric:
        return next(m for m in self.metrics if m.metric == key)

    def summary_table(self) -> Table:
        return Table(
            "summary",
            ["metric", "label", "value", "previous", "change_pct", "format"],
            [(m.metric, m.label, m.value, m.previous, m.change_pct, m.format) for m in self.metrics],
        )


def change_pct(current: Any, previous: Any) -> float | None:
    if previous in (None, 0) or current is None:
        return None
    return round(float((Decimal(str(current)) - Decimal(str(previous))) / Decimal(str(previous)) * 100), 1)


def _sum(rows: list[dict], key: str) -> Decimal:
    return sum((Decimal(str(r[key])) for r in rows), Decimal("0"))


def _months_back(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def build_snapshot(con: duckdb.DuckDBPyConnection, tz: str, as_of: datetime, *, demo: bool = False) -> Snapshot:
    day = as_of.astimezone(ZoneInfo(tz)).date() - timedelta(days=1)

    daily = run_report(con, "daily_sales", tz=tz, start=day - timedelta(days=59), end=day)
    rows = daily.records()
    current, previous = rows[-30:], rows[:-30]

    def window(key: str) -> tuple[Decimal, Decimal]:
        return _sum(current, key), _sum(previous, key)

    net, net_prev = window("net_sales")
    orders, orders_prev = window("orders")
    new_customers, new_prev = window("new_customers")
    refunds, refunds_prev = window("refunds")
    sub_sales, sub_prev = window("subscription_sales")
    aov = (net / orders).quantize(Decimal("0.01")) if orders else Decimal("0")
    aov_prev = (net_prev / orders_prev).quantize(Decimal("0.01")) if orders_prev else Decimal("0")
    share = round(float(sub_sales / net * 100), 1) if net else 0.0
    share_prev = round(float(sub_prev / net_prev * 100), 1) if net_prev else 0.0

    first_month = _months_back(day, 11)
    mrr = run_report(con, "mrr", tz=tz, start=first_month, end=day)
    mrr_rows = mrr.records()
    this_month = mrr_rows[-1]
    last_month = mrr_rows[-2] if len(mrr_rows) > 1 else {}
    month_before = mrr_rows[-3] if len(mrr_rows) > 2 else {}

    recon = reconcile(con, as_of)
    severities = recon.by_severity()

    metrics = [
        Metric("as_of", "Data through", day.isoformat(), format="text"),
        Metric("net_sales_30d", "Net sales (30 days)", net, net_prev, change_pct(net, net_prev), "money"),
        Metric("orders_30d", "Orders (30 days)", int(orders), int(orders_prev), change_pct(orders, orders_prev)),
        Metric("aov_30d", "Average order value", aov, aov_prev, change_pct(aov, aov_prev), "money"),
        Metric(
            "new_customers_30d", "New customers (30 days)", int(new_customers), int(new_prev), change_pct(new_customers, new_prev)
        ),
        Metric("subscription_share_30d", "Share of sales from subscriptions", share, share_prev, None, "percent"),
        Metric("refunds_30d", "Refunds (30 days)", refunds, refunds_prev, change_pct(refunds, refunds_prev), "money"),
        Metric(
            "mrr",
            "Monthly recurring revenue",
            this_month["mrr"],
            last_month.get("mrr"),
            change_pct(this_month["mrr"], last_month.get("mrr")),
            "money",
        ),
        Metric(
            "active_subscriptions",
            "Active subscriptions",
            this_month["active_subscriptions"],
            last_month.get("active_subscriptions"),
            change_pct(this_month["active_subscriptions"], last_month.get("active_subscriptions")),
        ),
        Metric(
            "churn_rate",
            "Churn (last full month)",
            last_month.get("churn_rate_pct"),
            month_before.get("churn_rate_pct"),
            None,
            "percent",
        ),
        Metric("issues_high", "High-priority data issues", severities.get("high", 0)),
        Metric("issues_medium", "Medium-priority data issues", severities.get("medium", 0)),
    ]

    tables = {
        "daily_sales": Table(daily.name, daily.columns, daily.rows[-30:]),
        "mrr": mrr,
        "cohort_retention": run_report(con, "cohort_retention", tz=tz, start=first_month, end=day),
        "product_performance": run_report(con, "product_performance", tz=tz, start=day - timedelta(days=29), end=day),
        "revenue_by_system": run_report(con, "revenue_by_system", tz=tz, start=day - timedelta(days=13), end=day),
    }

    return Snapshot(as_of=as_of, day=day, timezone=tz, metrics=metrics, tables=tables, reconciliation=recon, demo=demo)
