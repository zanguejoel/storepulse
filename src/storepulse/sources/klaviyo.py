"""Klaviyo API (JSON:API, revision 2025-07-15): "Placed Order" events."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import datetime

import httpx

from storepulse.http import ApiClient, ApiError
from storepulse.util import money, parse_ts

BASE_URL = "https://a.klaviyo.com/api"
REVISION = "2025-07-15"


def normalize_event(raw: dict, emails: dict[str, str | None]) -> dict:
    attributes = raw.get("attributes") or {}
    props = attributes.get("event_properties") or {}
    profile_id = ((raw.get("relationships") or {}).get("profile") or {}).get("data", {}).get("id")
    order_id = props.get("$event_id") or props.get("OrderId")
    return {
        "id": raw["id"],
        "email": (emails.get(profile_id) or "").lower() or None,
        "occurred_at": parse_ts(attributes["datetime"]),
        "value": money(props.get("$value")),
        # Shopify's integration sends the numeric order id as $event_id.
        "order_id": str(order_id) if order_id is not None else None,
    }


class KlaviyoClient:
    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api = ApiClient(
            "klaviyo",
            BASE_URL,
            {
                "Authorization": f"Klaviyo-API-Key {api_key}",
                "revision": REVISION,
                "Accept": "application/vnd.api+json",
            },
            transport=transport,
            sleep=sleep,
        )

    def _pages(self, path: str, params: dict | None) -> Iterator[dict]:
        url: str | None = path
        while url:
            body = self.api.get_json(url, params=params)
            yield body
            # links.next is an absolute URL that already carries the filters and the page cursor.
            url, params = (body.get("links") or {}).get("next"), None

    def find_metric_id(self, name: str) -> str:
        for page in self._pages("/metrics", {}):
            for metric in page.get("data") or []:
                if (metric.get("attributes") or {}).get("name") == name:
                    return metric["id"]
        raise ApiError("klaviyo", f'No metric named "{name}". Check KLAVIYO_PLACED_ORDER_METRIC.')

    def iter_placed_orders(self, metric_id: str, since: datetime | None = None) -> Iterator[dict]:
        condition = f'equals(metric_id,"{metric_id}")'
        if since:
            condition = f"and({condition},greater-or-equal(datetime,{since.isoformat()}))"
        params = {"filter": condition, "include": "profile", "fields[profile]": "email", "sort": "datetime"}

        for page in self._pages("/events", params):
            emails = {
                item["id"]: (item.get("attributes") or {}).get("email")
                for item in page.get("included") or []
                if item.get("type") == "profile"
            }
            for raw in page.get("data") or []:
                yield normalize_event(raw, emails)
