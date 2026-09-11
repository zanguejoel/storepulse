from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from storepulse.demo.generator import generate
from storepulse.demo.mock_apis import MockKlaviyo, MockRecharge, MockShopify
from storepulse.http import ApiError
from storepulse.sources.klaviyo import KlaviyoClient
from storepulse.sources.recharge import RechargeClient, normalize_subscription
from storepulse.sources.shopify import ShopifyClient, numeric_id

AS_OF = datetime(2026, 9, 10, 12, tzinfo=UTC)
DATA = generate(AS_OF)


def shopify(sleeps, **mock_kwargs) -> ShopifyClient:
    mock = MockShopify(DATA.shopify_orders, **mock_kwargs)
    return ShopifyClient(
        "demo-store", "demo-shopify-token", transport=httpx.MockTransport(mock), sleep=sleeps.append, page_size=250
    )


def test_shopify_pages_through_every_order_and_normalises_it():
    orders = list(shopify([], throttle_on_call=None).iter_orders())

    assert len(orders) == len(DATA.shopify_orders)
    assert all(o["id"].isdigit() for o in orders)
    assert sum(o["is_test"] for o in orders) == 5
    first = orders[0]
    assert isinstance(first["total_price"], Decimal)
    assert first["created_at"].tzinfo is not None
    assert first["line_items"] and first["line_items"][0]["order_id"] == first["id"]


def test_gid_to_numeric_id():
    assert numeric_id("gid://shopify/Order/6100000000123") == "6100000000123"
    assert numeric_id(None) is None


def test_shopify_waits_out_a_throttled_query_using_throttle_status():
    sleeps = []
    client = shopify(sleeps, throttle_on_call=1)

    assert len(list(client.iter_orders())) == len(DATA.shopify_orders)
    # (requested 252 - available 40) / restore rate 100 per second
    assert sleeps == [pytest.approx(2.12)]


def test_shopify_incremental_sync_only_returns_recent_changes():
    since = datetime(2026, 9, 1, tzinfo=UTC)
    orders = list(shopify([], throttle_on_call=None).iter_orders(since))

    assert 0 < len(orders) < len(DATA.shopify_orders)
    assert all(o["updated_at"] >= since for o in orders)


def test_recharge_follows_cursors_without_resending_filters():
    # The mock returns 422 if filters are sent alongside a cursor, like the real API.
    sleeps = []
    mock = MockRecharge(DATA.recharge_subscriptions, DATA.recharge_charges)
    client = RechargeClient("demo-recharge-token", transport=httpx.MockTransport(mock), sleep=sleeps.append, page_size=50)
    since = datetime(2026, 6, 1, tzinfo=UTC)

    charges = list(client.iter_charges(since))

    expected = [c for c in DATA.recharge_charges if datetime.fromisoformat(c["updated_at"]) >= since]
    assert len(charges) == len(expected) > 50
    assert sleeps == [2.0]  # the mock's one 429 with Retry-After: 2
    assert all(c["shopify_order_id"] is None or c["shopify_order_id"].isdigit() for c in charges)


def test_expired_subscriptions_get_an_end_date():
    row = normalize_subscription(
        {
            "id": 1,
            "customer_id": 2,
            "status": "expired",
            "price": "20.00",
            "quantity": 1,
            "order_interval_unit": "months",
            "order_interval_frequency": "3",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cancelled_at": None,
        }
    )

    assert row["ended_at"] == datetime(2026, 4, 1, tzinfo=UTC)
    assert row["interval_unit"] == "month"
    assert row["interval_frequency"] == 3


def test_klaviyo_follows_next_links_and_joins_profile_emails():
    sleeps = []
    mock = MockKlaviyo(DATA.klaviyo_events, DATA.klaviyo_profiles)
    client = KlaviyoClient("pk_demo", transport=httpx.MockTransport(mock), sleep=sleeps.append)

    metric_id = client.find_metric_id("Placed Order")
    events = list(client.iter_placed_orders(metric_id))

    assert metric_id == "PLACEDORDER"
    assert len(events) == len(DATA.klaviyo_events) > MockKlaviyo.PAGE_SIZE
    assert all(e["email"] and e["email"].endswith("@example.com") for e in events)
    assert sleeps == [1.0]


def test_klaviyo_unknown_metric_is_explained():
    client = KlaviyoClient("pk_demo", transport=httpx.MockTransport(MockKlaviyo([], [], rate_limit_on_call=None)))

    with pytest.raises(ApiError, match="KLAVIYO_PLACED_ORDER_METRIC"):
        client.find_metric_id("Ordered Product Typo")
