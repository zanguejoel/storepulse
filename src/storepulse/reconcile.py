"""
Cross-system checks: do Shopify, Recharge and Klaviyo agree?

Each check is one SQL query plus a plain-English explanation of what a hit means and
what to do about it, written for the ops team rather than for developers.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import duckdb

from storepulse.reports import Table

SEVERITY_ORDER = {"high": 3, "medium": 2, "low": 1, "info": 0}
GRACE = timedelta(hours=2)  # integrations lag a little; don't flag brand-new records


def _usd(value: Any) -> str:
    return f"${Decimal(value):,.2f}"


def _day(value: datetime) -> str:
    return f"{value:%b %d, %Y}"


@dataclass(frozen=True)
class Check:
    key: str
    title: str
    severity: str
    meaning: str
    sql: str
    describe: Callable[[dict[str, Any]], str]


@dataclass(frozen=True)
class Issue:
    check: str
    severity: str
    reference: str
    summary: str
    shopify_amount: Decimal | None
    other_amount: Decimal | None


def _mismatch(row: dict[str, Any]) -> str:
    diff = row["other_amount"] - row["shopify_amount"]
    direction = "more" if diff > 0 else "less"
    return (
        f"Recharge charge {row['reference']} is {_usd(abs(diff))} {direction} than Shopify order "
        f"{row['order_name']} ({_usd(row['other_amount'])} vs {_usd(row['shopify_amount'])})"
    )


CHECKS: tuple[Check, ...] = (
    Check(
        key="charge_without_order",
        title="Recharge charge with no Shopify order",
        severity="high",
        meaning=(
            "The customer was charged in Recharge but no matching order exists in Shopify, so nothing "
            "gets shipped. Find the charge in Recharge and re-send it to Shopify (or create the order by hand)."
        ),
        sql="""
            SELECT c.id AS reference, c.processed_at AS occurred_at, NULL AS shopify_amount,
                   c.total_price AS other_amount, c.shopify_order_id AS expected_order, c.email
            FROM recharge_charges c
            LEFT JOIN shopify_orders o ON o.id = c.shopify_order_id
            WHERE c.status = 'success' AND o.id IS NULL AND c.processed_at < $cutoff
            ORDER BY c.processed_at
        """,
        describe=lambda r: (
            f"Recharge charge {r['reference']} ({r['email']}) for {_usd(r['other_amount'])} on "
            f"{_day(r['occurred_at'])} has no Shopify order"
            + (f" (expected order id {r['expected_order']})" if r["expected_order"] else "")
        ),
    ),
    Check(
        key="charge_amount_mismatch",
        title="Recharge and Shopify disagree on the amount",
        severity="high",
        meaning=(
            "A subscription charge and the Shopify order it created have different totals. Usually shipping "
            "or tax is set differently in Recharge and Shopify, or the order was edited afterwards. "
            "Subscription revenue won't tie out between the two until the settings match."
        ),
        sql="""
            SELECT c.id AS reference, c.processed_at AS occurred_at, o.total_price AS shopify_amount,
                   c.total_price AS other_amount, o.name AS order_name
            FROM recharge_charges c
            JOIN shopify_orders o ON o.id = c.shopify_order_id
            WHERE c.status = 'success' AND abs(c.total_price - o.total_price) > 0.01
            ORDER BY c.processed_at
        """,
        describe=_mismatch,
    ),
    Check(
        key="subscription_order_without_charge",
        title="Subscription order Recharge doesn't know about",
        severity="medium",
        meaning=(
            "Shopify has an order tagged as a subscription, but no Recharge charge points to it. Either a "
            "charge failed to sync or someone tagged a regular order by hand. Recharge will report less "
            "subscription revenue than Shopify."
        ),
        sql="""
            SELECT o.name AS reference, o.created_at AS occurred_at, o.total_price AS shopify_amount,
                   NULL AS other_amount, o.email
            FROM shopify_orders o
            WHERE o.is_subscription AND NOT o.is_test AND o.created_at < $cutoff
              AND NOT EXISTS (SELECT 1 FROM recharge_charges c WHERE c.shopify_order_id = o.id)
            ORDER BY o.created_at
        """,
        describe=lambda r: (
            f"Subscription order {r['reference']} ({r['email']}, {_usd(r['shopify_amount'])}, "
            f"{_day(r['occurred_at'])}) has no Recharge charge"
        ),
    ),
    Check(
        key="order_missing_in_klaviyo",
        title="Order never reached Klaviyo",
        severity="medium",
        meaning=(
            "Klaviyo has no 'Placed Order' event for this order, so post-purchase emails didn't go out and "
            "Klaviyo under-reports revenue. Check the Shopify integration in Klaviyo is connected. Orders "
            "created by apps or imports are the usual one-off cause."
        ),
        # Only orders after Klaviyo's first synced event, so a partial Klaviyo sync can't cause false alarms.
        sql="""
            SELECT o.name AS reference, o.created_at AS occurred_at, o.total_price AS shopify_amount,
                   NULL AS other_amount, o.email
            FROM shopify_orders o
            WHERE NOT o.is_test AND o.cancelled_at IS NULL AND o.created_at < $cutoff
              AND o.created_at >= (SELECT min(occurred_at) FROM klaviyo_events)
              AND NOT EXISTS (SELECT 1 FROM klaviyo_events e WHERE e.order_id = o.id)
            ORDER BY o.created_at
        """,
        describe=lambda r: (
            f"Order {r['reference']} ({r['email']}, {_usd(r['shopify_amount'])}, {_day(r['occurred_at'])}) "
            "is missing from Klaviyo"
        ),
    ),
    Check(
        key="klaviyo_value_mismatch",
        title="Klaviyo order value differs from Shopify",
        severity="low",
        meaning=(
            "Klaviyo recorded a different value than Shopify's order total, usually because tax or shipping "
            "was left out or a different currency was used. Flows still work, but don't use Klaviyo revenue "
            "for finance numbers."
        ),
        sql="""
            WITH first_event AS (
                SELECT order_id, arg_min(value, occurred_at) AS value
                FROM klaviyo_events
                WHERE order_id IS NOT NULL
                GROUP BY order_id
            )
            SELECT o.name AS reference, o.created_at AS occurred_at, o.total_price AS shopify_amount,
                   e.value AS other_amount
            FROM first_event e
            JOIN shopify_orders o ON o.id = e.order_id
            WHERE abs(e.value - o.total_price) > 0.01
            ORDER BY o.created_at
        """,
        describe=lambda r: (
            f"Order {r['reference']}: Klaviyo says {_usd(r['other_amount'])}, Shopify says {_usd(r['shopify_amount'])}"
        ),
    ),
    Check(
        key="duplicate_klaviyo_event",
        title="Order tracked more than once in Klaviyo",
        severity="low",
        meaning=(
            "The same order was sent to Klaviyo more than once, often because two integrations (or a custom "
            "script plus the official app) both track 'Placed Order'. Revenue is double counted and customers "
            "may get duplicate emails."
        ),
        sql="""
            SELECT coalesce(o.name, e.order_id) AS reference, min(e.occurred_at) AS occurred_at,
                   any_value(o.total_price) AS shopify_amount, sum(e.value) AS other_amount, count(*) AS events
            FROM klaviyo_events e
            LEFT JOIN shopify_orders o ON o.id = e.order_id
            WHERE e.order_id IS NOT NULL
            GROUP BY e.order_id, o.name
            HAVING count(*) > 1
            ORDER BY occurred_at
        """,
        describe=lambda r: f"Order {r['reference']} was tracked {r['events']} times in Klaviyo",
    ),
    Check(
        key="test_orders_present",
        title="Test orders in the data",
        severity="info",
        meaning=(
            "Test orders are excluded from every StorePulse report. Listed so you know why StorePulse and "
            "some other dashboards may differ slightly."
        ),
        sql="""
            SELECT name AS reference, created_at AS occurred_at, total_price AS shopify_amount, NULL AS other_amount
            FROM shopify_orders
            WHERE is_test
            ORDER BY created_at
        """,
        describe=lambda r: f"Test order {r['reference']} ({_day(r['occurred_at'])}) is excluded from reports",
    ),
)


@dataclass
class Reconciliation:
    as_of: datetime
    issues: list[Issue]

    def count(self, check: str) -> int:
        return sum(1 for issue in self.issues if issue.check == check)

    def by_severity(self) -> Counter:
        return Counter(issue.severity for issue in self.issues)

    def worst(self) -> str | None:
        return max((i.severity for i in self.issues), key=SEVERITY_ORDER.__getitem__, default=None)

    def summary(self, examples: int = 8) -> list[dict[str, Any]]:
        return [
            {
                "key": check.key,
                "title": check.title,
                "severity": check.severity,
                "count": self.count(check.key),
                "meaning": check.meaning,
                "examples": [i.summary for i in self.issues if i.check == check.key][:examples],
            }
            for check in CHECKS
        ]

    def table(self) -> Table:
        return Table(
            "reconciliation",
            ["check", "severity", "reference", "summary", "shopify_amount", "other_amount"],
            [(i.check, i.severity, i.reference, i.summary, i.shopify_amount, i.other_amount) for i in self.issues],
        )


def reconcile(con: duckdb.DuckDBPyConnection, as_of: datetime, grace: timedelta = GRACE) -> Reconciliation:
    cutoff = as_of - grace
    issues: list[Issue] = []
    for check in CHECKS:
        cursor = con.execute(check.sql, {"cutoff": cutoff}) if "$cutoff" in check.sql else con.execute(check.sql)
        columns = [d[0] for d in cursor.description]
        for values in cursor.fetchall():
            row = dict(zip(columns, values, strict=True))
            issues.append(
                Issue(
                    check=check.key,
                    severity=check.severity,
                    reference=str(row["reference"]),
                    summary=check.describe(row),
                    shopify_amount=row["shopify_amount"],
                    other_amount=row["other_amount"],
                )
            )
    return Reconciliation(as_of, issues)
