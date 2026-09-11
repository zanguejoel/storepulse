from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from storepulse.warehouse import Warehouse

TZ = "America/Toronto"


def ts(value: str) -> datetime:
    """'2026-06-10T16:00' -> aware UTC datetime."""
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


def d(value: str) -> Decimal:
    return Decimal(value)


def order(id: str, created: str, subtotal: str = "30.00", **overrides) -> dict:
    row = {
        "id": id,
        "name": f"#{id}",
        "email": f"customer{id}@example.com",
        "customer_id": f"c{id}",
        "created_at": ts(created),
        "processed_at": ts(created),
        "updated_at": ts(created),
        "cancelled_at": None,
        "financial_status": "paid",
        "currency": "CAD",
        "source_name": "web",
        "tags": "",
        "is_test": False,
        "is_subscription": False,
        "subtotal": d(subtotal),
        "total_discounts": d("0.00"),
        "total_tax": d("3.90"),
        "total_shipping": d("0.00"),
        "total_price": d(subtotal) + d("3.90"),
        "total_refunded": d("0.00"),
        "line_items": [
            {
                "id": f"{id}-1",
                "order_id": id,
                "sku": "SKU-A",
                "title": "Product A",
                "quantity": 1,
                "unit_price": d(subtotal),
                "total_discount": d("0.00"),
            }
        ],
    }
    for key, value in overrides.items():
        row[key] = ts(value) if key.endswith("_at") and isinstance(value, str) else value
    return row


def subscription(
    id: str,
    created: str,
    ended: str | None = None,
    price: str = "30.00",
    unit: str = "month",
    frequency: int = 1,
    quantity: int = 1,
) -> dict:
    return {
        "id": id,
        "customer_id": f"rc{id}",
        "status": "cancelled" if ended else "active",
        "product_title": "Whey",
        "sku": "WHEY",
        "price": d(price),
        "quantity": quantity,
        "interval_unit": unit,
        "interval_frequency": frequency,
        "created_at": ts(created),
        "cancelled_at": ts(ended) if ended else None,
        "ended_at": ts(ended) if ended else None,
        "cancellation_reason": None,
        "updated_at": ts(ended or created),
    }


def charge(id: str, order_id: str | None, total: str, processed: str, status: str = "success") -> dict:
    return {
        "id": id,
        "customer_id": "rc1",
        "email": "sub@example.com",
        "status": status,
        "total_price": d(total),
        "processed_at": ts(processed),
        "scheduled_at": ts(processed),
        "shopify_order_id": order_id,
        "updated_at": ts(processed),
    }


def event(id: str, order_id: str | None, value: str, occurred: str) -> dict:
    return {"id": id, "email": "sub@example.com", "occurred_at": ts(occurred), "value": d(value), "order_id": order_id}


@pytest.fixture
def wh():
    warehouse = Warehouse()
    yield warehouse
    warehouse.close()
