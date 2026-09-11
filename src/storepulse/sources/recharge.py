"""Recharge API (version 2021-11): subscriptions and charges."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import datetime

import httpx

from storepulse.http import ApiClient
from storepulse.util import money, parse_ts

BASE_URL = "https://api.rechargeapps.com"
API_VERSION = "2021-11"
ENDED_STATUSES = {"cancelled", "expired"}


def normalize_subscription(raw: dict) -> dict:
    status = (raw.get("status") or "").lower()
    cancelled_at = parse_ts(raw.get("cancelled_at"))
    updated_at = parse_ts(raw["updated_at"])
    return {
        "id": str(raw["id"]),
        "customer_id": str(raw["customer_id"]),
        "status": status,
        "product_title": raw.get("product_title"),
        "sku": raw.get("sku"),
        "price": money(raw.get("price")),
        "quantity": int(raw.get("quantity") or 1),
        "interval_unit": (raw.get("order_interval_unit") or "month").lower().rstrip("s"),
        "interval_frequency": int(raw.get("order_interval_frequency") or 1),
        "created_at": parse_ts(raw["created_at"]),
        "cancelled_at": cancelled_at,
        # Expired (e.g. finished prepaid) subscriptions have no cancelled_at. Without an end
        # date they would count as active forever and inflate MRR, so fall back to updated_at.
        "ended_at": cancelled_at or (updated_at if status in ENDED_STATUSES else None),
        "cancellation_reason": raw.get("cancellation_reason"),
        "updated_at": updated_at,
    }


def normalize_charge(raw: dict) -> dict:
    customer = raw.get("customer") or {}
    return {
        "id": str(raw["id"]),
        "customer_id": str(customer.get("id") or raw.get("customer_id") or ""),
        "email": (customer.get("email") or "").lower() or None,
        "status": (raw.get("status") or "").lower(),
        "total_price": money(raw.get("total_price")),
        "processed_at": parse_ts(raw.get("processed_at")),
        "scheduled_at": parse_ts(raw.get("scheduled_at")),
        # The numeric Shopify order id this charge created (None until it has been processed).
        "shopify_order_id": (raw.get("external_order_id") or {}).get("ecommerce") or None,
        "updated_at": parse_ts(raw["updated_at"]),
    }


class RechargeClient:
    def __init__(
        self,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        page_size: int = 250,
    ) -> None:
        self.api = ApiClient(
            "recharge",
            BASE_URL,
            {"X-Recharge-Access-Token": token, "X-Recharge-Version": API_VERSION, "Accept": "application/json"},
            transport=transport,
            sleep=sleep,
        )
        self.page_size = page_size

    def _paginate(self, resource: str, filters: dict) -> Iterator[dict]:
        params = {"limit": self.page_size, **filters}
        while True:
            body = self.api.get_json(f"/{resource}", params=params)
            yield from body.get(resource) or []
            cursor = body.get("next_cursor")
            if not cursor:
                return
            # Recharge rejects filter params sent alongside a cursor. The cursor already encodes them.
            params = {"limit": self.page_size, "cursor": cursor}

    @staticmethod
    def _since(updated_since: datetime | None) -> dict:
        return {"updated_at_min": updated_since.isoformat()} if updated_since else {}

    def iter_subscriptions(self, updated_since: datetime | None = None) -> Iterator[dict]:
        for raw in self._paginate("subscriptions", self._since(updated_since)):
            yield normalize_subscription(raw)

    def iter_charges(self, updated_since: datetime | None = None) -> Iterator[dict]:
        for raw in self._paginate("charges", self._since(updated_since)):
            yield normalize_charge(raw)
