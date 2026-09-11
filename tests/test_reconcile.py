from datetime import UTC, datetime
from decimal import Decimal

import pytest

from storepulse.reconcile import reconcile
from tests.conftest import charge, event, order

AS_OF = datetime(2026, 6, 10, tzinfo=UTC)


@pytest.fixture
def clean(wh):
    """One subscription order that Shopify, Recharge and Klaviyo all agree on."""
    wh.upsert_orders([order("100", "2026-06-01T10:00", is_subscription=True)])
    wh.upsert_charges([charge("900", "100", "33.90", "2026-06-01T10:00")])
    wh.upsert_events([event("e1", "100", "33.90", "2026-06-01T10:01")])
    return wh


def found(wh) -> dict[str, int]:
    result = reconcile(wh.con, AS_OF)
    return {k: v for k, v in ((c["key"], c["count"]) for c in result.summary()) if v}


def test_agreeing_systems_produce_no_issues(clean):
    assert found(clean) == {}


def test_charge_with_no_shopify_order_is_high_priority(clean):
    clean.upsert_charges(
        [
            charge("901", "555", "33.90", "2026-06-02T10:00"),
            charge("902", "556", "33.90", "2026-06-09T23:00"),  # within the 2h grace period: not yet
            charge("903", None, "33.90", "2026-06-02T10:00", status="error"),  # failed charges never create orders
        ]
    )

    result = reconcile(clean.con, AS_OF)

    assert found(clean) == {"charge_without_order": 1}
    assert result.worst() == "high"
    assert "expected order id 555" in result.issues[0].summary


def test_amount_mismatch_explains_the_difference(clean):
    clean.upsert_charges([charge("900", "100", "38.89", "2026-06-01T10:00")])

    result = reconcile(clean.con, AS_OF)

    assert found(clean) == {"charge_amount_mismatch": 1}
    assert "$4.99 more than Shopify order #100" in result.issues[0].summary


def test_subscription_order_without_a_charge(clean):
    clean.upsert_orders([order("101", "2026-06-02T10:00", is_subscription=True)])
    clean.upsert_events([event("e2", "101", "33.90", "2026-06-02T10:01")])

    assert found(clean) == {"subscription_order_without_charge": 1}


def test_orders_missing_from_klaviyo_ignore_cancelled_and_test_orders(clean):
    clean.upsert_orders(
        [
            order("102", "2026-06-03T10:00"),
            order("103", "2026-06-03T10:00", cancelled_at="2026-06-03T11:00"),
            order("104", "2026-06-03T10:00", is_test=True),
        ]
    )

    assert found(clean) == {"order_missing_in_klaviyo": 1, "test_orders_present": 1}


def test_orders_before_klaviyo_history_starts_are_not_flagged(clean):
    clean.upsert_orders([order("050", "2026-05-01T10:00")])  # before the first synced Klaviyo event

    assert found(clean) == {}


def test_klaviyo_value_mismatch_and_duplicates(clean):
    clean.upsert_events([event("e1", "100", "30.00", "2026-06-01T10:01"), event("e9", "100", "30.00", "2026-06-01T10:03")])

    result = reconcile(clean.con, AS_OF)

    assert found(clean) == {"klaviyo_value_mismatch": 1, "duplicate_klaviyo_event": 1}
    mismatch = next(i for i in result.issues if i.check == "klaviyo_value_mismatch")
    assert mismatch.other_amount == Decimal("30.00")
