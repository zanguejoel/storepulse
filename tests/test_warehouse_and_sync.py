from datetime import timedelta
from decimal import Decimal

from storepulse.sync import LOOKBACK, sync_shopify
from tests.conftest import order, ts


def test_upserting_twice_never_duplicates_and_keeps_the_latest(wh):
    wh.upsert_orders([order("1", "2026-06-01T10:00")])
    wh.upsert_orders([order("1", "2026-06-01T10:00", total_refunded=Decimal("33.90"))])

    assert wh.counts()["shopify_orders"] == 1
    assert wh.con.execute("SELECT total_refunded FROM shopify_orders").fetchone()[0] == Decimal("33.90")


def test_editing_an_order_replaces_its_line_items(wh):
    two_lines = order("1", "2026-06-01T10:00")
    two_lines["line_items"].append({**two_lines["line_items"][0], "id": "1-2", "sku": "SKU-B"})
    wh.upsert_orders([two_lines])

    wh.upsert_orders([order("1", "2026-06-01T10:00")])  # edited: one line removed

    assert wh.con.execute("SELECT count(*) FROM shopify_line_items").fetchone()[0] == 1


def test_duplicate_keys_in_one_batch_resolve_to_the_last_row(wh):
    wh.upsert_orders([order("1", "2026-06-01T10:00", subtotal="10.00"), order("1", "2026-06-01T10:00", subtotal="20.00")])

    assert wh.con.execute("SELECT subtotal FROM shopify_orders").fetchone()[0] == Decimal("20.00")


class FakeShopify:
    """Records the `since` each sync asks for."""

    def __init__(self, pages):
        self.pages = list(pages)
        self.asked = []
        self.api = type("Api", (), {"retries": 0})()

    def iter_orders(self, since):
        self.asked.append(since)
        return iter(self.pages.pop(0))


def test_sync_resumes_from_the_watermark_with_a_small_overlap(wh):
    client = FakeShopify(
        [
            [order("1", "2026-06-01T10:00"), order("2", "2026-06-02T10:00")],
            [order("2", "2026-06-02T10:00", updated_at="2026-06-03T09:00")],
        ]
    )

    first = sync_shopify(client, wh)
    second = sync_shopify(client, wh)

    assert client.asked[0] is None  # first run: full history
    assert client.asked[1] == ts("2026-06-02T10:00") - LOOKBACK
    assert (first.rows, second.rows) == (2, 1)
    assert wh.watermark("shopify", "orders") == ts("2026-06-03T09:00")
    assert wh.counts()["shopify_orders"] == 2


def test_full_resync_ignores_the_watermark(wh):
    client = FakeShopify([[order("1", "2026-06-01T10:00")], [order("1", "2026-06-01T10:00")]])
    sync_shopify(client, wh)

    sync_shopify(client, wh, full=True)

    assert client.asked == [None, None]


def test_an_empty_sync_keeps_the_previous_watermark(wh):
    client = FakeShopify([[order("1", "2026-06-01T10:00")], []])
    sync_shopify(client, wh)
    sync_shopify(client, wh)

    assert wh.watermark("shopify", "orders") == ts("2026-06-01T10:00")
    assert client.asked[1] == ts("2026-06-01T10:00") - timedelta(minutes=10)
