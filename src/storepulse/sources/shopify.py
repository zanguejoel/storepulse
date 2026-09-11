"""Shopify Admin GraphQL API: orders, incrementally by updated_at."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import httpx

from storepulse.http import ApiClient, ApiError
from storepulse.util import money, parse_ts

log = logging.getLogger(__name__)

ORDERS_QUERY = """
query Orders($first: Int!, $after: String, $query: String) {
  orders(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id name createdAt processedAt updatedAt cancelledAt test email
      displayFinancialStatus currencyCode tags sourceName
      customer { id }
      subtotalPriceSet { shopMoney { amount } }
      totalDiscountsSet { shopMoney { amount } }
      totalTaxSet { shopMoney { amount } }
      totalShippingPriceSet { shopMoney { amount } }
      totalPriceSet { shopMoney { amount } }
      totalRefundedSet { shopMoney { amount } }
      lineItems(first: 50) {
        pageInfo { hasNextPage }
        nodes {
          id sku title quantity
          originalUnitPriceSet { shopMoney { amount } }
          totalDiscountSet { shopMoney { amount } }
        }
      }
    }
  }
}
"""

MAX_THROTTLE_RETRIES = 6


def numeric_id(gid: str | None) -> str | None:
    """'gid://shopify/Order/6100000000123' -> '6100000000123'.

    Recharge and Klaviyo refer to orders by the numeric id, so every join depends on this.
    """
    return gid.rsplit("/", 1)[-1] if gid else None


def _amount(money_set: dict | None) -> Any:
    return money(money_set["shopMoney"]["amount"] if money_set else None)


def normalize_order(node: dict) -> dict:
    tags = [t.strip() for t in node.get("tags") or []]
    order_id = numeric_id(node["id"])
    line_items = node.get("lineItems") or {}
    if (line_items.get("pageInfo") or {}).get("hasNextPage"):
        log.warning("order %s has more than 50 line items; only the first 50 were synced", node.get("name"))

    return {
        "id": order_id,
        "name": node.get("name"),
        "email": (node.get("email") or "").lower() or None,
        "customer_id": numeric_id((node.get("customer") or {}).get("id")),
        "created_at": parse_ts(node["createdAt"]),
        "processed_at": parse_ts(node.get("processedAt")),
        "updated_at": parse_ts(node["updatedAt"]),
        "cancelled_at": parse_ts(node.get("cancelledAt")),
        "financial_status": (node.get("displayFinancialStatus") or "").lower() or None,
        "currency": node.get("currencyCode"),
        "source_name": node.get("sourceName"),
        "tags": ", ".join(tags),
        "is_test": bool(node.get("test")),
        # Recharge tags the Shopify orders it creates; sourceName covers Shopify's native subscriptions.
        "is_subscription": any(t.lower().startswith("subscription") for t in tags)
        or node.get("sourceName") == "subscription_contract",
        "subtotal": _amount(node.get("subtotalPriceSet")),
        "total_discounts": _amount(node.get("totalDiscountsSet")),
        "total_tax": _amount(node.get("totalTaxSet")),
        "total_shipping": _amount(node.get("totalShippingPriceSet")),
        "total_price": _amount(node.get("totalPriceSet")),
        "total_refunded": _amount(node.get("totalRefundedSet")),
        "line_items": [
            {
                "id": numeric_id(item["id"]),
                "order_id": order_id,
                "sku": item.get("sku") or None,
                "title": item.get("title"),
                "quantity": int(item.get("quantity") or 0),
                "unit_price": _amount(item.get("originalUnitPriceSet")),
                "total_discount": _amount(item.get("totalDiscountSet")),
            }
            for item in line_items.get("nodes") or []
        ],
    }


class ShopifyClient:
    def __init__(
        self,
        store: str,
        token: str,
        api_version: str = "2025-07",
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        page_size: int = 100,
    ) -> None:
        store = store.removesuffix(".myshopify.com")
        self.api = ApiClient(
            "shopify",
            f"https://{store}.myshopify.com/admin/api/{api_version}",
            {"X-Shopify-Access-Token": token, "Content-Type": "application/json"},
            transport=transport,
            sleep=sleep,
        )
        self.page_size = page_size
        self._sleep = sleep

    def graphql(self, query: str, variables: dict) -> dict:
        """
        Run a query, respecting Shopify's cost-based rate limit.

        Shopify returns HTTP 200 with a THROTTLED error rather than a 429, so the
        generic retry logic never sees it. We wait just long enough for the bucket to
        refill, using the throttleStatus Shopify sends with every response.
        """
        for _ in range(MAX_THROTTLE_RETRIES):
            payload = self.api.post_json("/graphql.json", {"query": query, "variables": variables})
            errors = payload.get("errors") or []
            cost = (payload.get("extensions") or {}).get("cost") or {}

            if any((e.get("extensions") or {}).get("code") == "THROTTLED" for e in errors):
                self._wait_for_budget(cost)
                continue
            if errors:
                raise ApiError("shopify", "GraphQL error: " + "; ".join(e.get("message", "?") for e in errors))

            # Pace ourselves: if the next query would overdraw the bucket, wait now rather than get throttled.
            status = cost.get("throttleStatus") or {}
            if status and status.get("currentlyAvailable", 0) < cost.get("requestedQueryCost", 0):
                self._wait_for_budget(cost)
            return payload["data"]

        raise ApiError("shopify", f"still throttled after {MAX_THROTTLE_RETRIES} attempts")

    def _wait_for_budget(self, cost: dict) -> None:
        status = cost.get("throttleStatus") or {}
        needed = cost.get("requestedQueryCost", 100) - status.get("currentlyAvailable", 0)
        seconds = max(needed / (status.get("restoreRate") or 50), 1.0)
        self.api.retries += 1
        log.warning("shopify: query cost budget exhausted, waiting %.1fs", seconds)
        self._sleep(seconds)

    def iter_orders(self, updated_since: datetime | None = None) -> Iterator[dict]:
        search = f"updated_at:>='{updated_since.isoformat()}'" if updated_since else None
        cursor = None
        while True:
            data = self.graphql(ORDERS_QUERY, {"first": self.page_size, "after": cursor, "query": search})
            connection = data["orders"]
            for node in connection["nodes"]:
                yield normalize_order(node)
            if not connection["pageInfo"]["hasNextPage"]:
                return
            cursor = connection["pageInfo"]["endCursor"]
