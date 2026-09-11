"""
In-process fakes of the three APIs, plugged into httpx via MockTransport.

They implement the parts of each contract our clients rely on: auth headers, cursor
pagination, incremental filters, and one rate-limit response each (Shopify's
THROTTLED GraphQL error, and 429 + Retry-After for Recharge and Klaviyo). They also
enforce Recharge's rule that filters can't be sent together with a cursor.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from urllib.parse import urlencode

import httpx

from storepulse.demo.generator import DemoData
from storepulse.util import parse_ts


def _encode(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode()).decode()


def _decode(cursor: str | None) -> int:
    return int(base64.urlsafe_b64decode(cursor.encode()).decode()) if cursor else 0


class MockShopify:
    COST = {"requestedQueryCost": 252, "actualQueryCost": 102}

    def __init__(self, nodes: list[dict], token: str = "demo-shopify-token", throttle_on_call: int | None = 2):
        self.nodes = sorted(nodes, key=lambda n: (n["updatedAt"], n["id"]))
        self.token = token
        self.throttle_on_call = throttle_on_call
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Shopify-Access-Token") != self.token:
            return httpx.Response(401, json={"errors": "[API] Invalid API key or access token"})
        self.calls += 1
        if self.calls == self.throttle_on_call:
            return httpx.Response(
                200,
                json={
                    "errors": [{"message": "Throttled", "extensions": {"code": "THROTTLED"}}],
                    "extensions": {
                        "cost": {
                            **self.COST,
                            "throttleStatus": {"maximumAvailable": 2000.0, "currentlyAvailable": 40, "restoreRate": 100.0},
                        }
                    },
                },
            )

        variables = json.loads(request.content)["variables"]
        nodes = self.nodes
        match = re.search(r"updated_at:>='([^']+)'", variables.get("query") or "")
        if match:
            since = parse_ts(match.group(1))
            nodes = [n for n in nodes if parse_ts(n["updatedAt"]) >= since]
        offset, size = _decode(variables.get("after")), variables["first"]
        page = nodes[offset : offset + size]
        return httpx.Response(
            200,
            json={
                "data": {
                    "orders": {
                        "nodes": page,
                        "pageInfo": {"hasNextPage": offset + size < len(nodes), "endCursor": _encode(offset + size)},
                    }
                },
                "extensions": {
                    "cost": {
                        **self.COST,
                        "throttleStatus": {"maximumAvailable": 2000.0, "currentlyAvailable": 1748, "restoreRate": 100.0},
                    }
                },
            },
        )


class MockRecharge:
    def __init__(
        self,
        subscriptions: list[dict],
        charges: list[dict],
        token: str = "demo-recharge-token",
        rate_limit_on_call: int | None = 2,
    ):
        self.data = {"subscriptions": subscriptions, "charges": charges}
        self.token = token
        self.rate_limit_on_call = rate_limit_on_call
        self.calls = 0
        self.cursors: dict[str, tuple[str, int, str | None]] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Recharge-Access-Token") != self.token:
            return httpx.Response(401, json={"errors": "Invalid token"})
        if request.headers.get("X-Recharge-Version") != "2021-11":
            return httpx.Response(400, json={"errors": "Unsupported X-Recharge-Version"})
        self.calls += 1
        if self.calls == self.rate_limit_on_call:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"errors": "Too many requests"})

        resource = request.url.path.strip("/")
        params = request.url.params
        limit = int(params.get("limit", 50))
        if "cursor" in params:
            if set(params) - {"cursor", "limit"}:
                return httpx.Response(422, json={"errors": "Filters are not allowed with a cursor"})
            resource_for_cursor, offset, since = self.cursors[params["cursor"]]
            assert resource_for_cursor == resource
        else:
            offset, since = 0, params.get("updated_at_min")

        rows = sorted(self.data[resource], key=lambda r: (r["updated_at"], r["id"]))
        if since:
            since_ts = parse_ts(since)
            rows = [r for r in rows if parse_ts(r["updated_at"]) >= since_ts]
        page = rows[offset : offset + limit]
        next_cursor = None
        if offset + limit < len(rows):
            next_cursor = _encode(len(self.cursors) + 1)
            self.cursors[next_cursor] = (resource, offset + limit, since)
        return httpx.Response(200, json={resource: page, "next_cursor": next_cursor, "previous_cursor": None})


class MockKlaviyo:
    BASE = "https://a.klaviyo.com/api"
    PAGE_SIZE = 200

    def __init__(self, events: list[dict], profiles: list[dict], api_key: str = "pk_demo", rate_limit_on_call: int | None = 3):
        self.events = sorted(events, key=lambda e: (e["attributes"]["datetime"], e["id"]))
        self.profiles = {p["id"]: p for p in profiles}
        self.api_key = api_key
        self.rate_limit_on_call = rate_limit_on_call
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != f"Klaviyo-API-Key {self.api_key}":
            return httpx.Response(401, json={"errors": [{"detail": "Missing or invalid private key."}]})
        if not request.headers.get("revision"):
            return httpx.Response(400, json={"errors": [{"detail": "revision header is required"}]})
        self.calls += 1
        if self.calls == self.rate_limit_on_call:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"errors": [{"detail": "Throttled"}]})

        if request.url.path == "/api/metrics":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"type": "metric", "id": "OPENEDEMAIL", "attributes": {"name": "Opened Email"}},
                        {"type": "metric", "id": "PLACEDORDER", "attributes": {"name": "Placed Order"}},
                    ],
                    "links": {"next": None},
                },
            )

        params = dict(request.url.params)
        metric = re.search(r'equals\(metric_id,"([^"]+)"\)', params.get("filter", ""))
        since = re.search(r"greater-or-equal\(datetime,([^)]+)\)", params.get("filter", ""))
        rows = [e for e in self.events if metric and e["relationships"]["metric"]["data"]["id"] == metric.group(1)]
        if since:
            since_ts = datetime.fromisoformat(since.group(1))
            rows = [e for e in rows if parse_ts(e["attributes"]["datetime"]) >= since_ts]

        offset = _decode(params.pop("page[cursor]", None))
        page = rows[offset : offset + self.PAGE_SIZE]
        next_link = None
        if offset + self.PAGE_SIZE < len(rows):
            next_link = f"{self.BASE}/events?{urlencode({**params, 'page[cursor]': _encode(offset + self.PAGE_SIZE)})}"

        included = []
        if "profile" in params.get("include", ""):
            ids = {e["relationships"]["profile"]["data"]["id"] for e in page}
            included = [self.profiles[i] for i in sorted(ids) if i in self.profiles]
        return httpx.Response(
            200, json={"data": page, "included": included, "links": {"self": str(request.url), "next": next_link}}
        )


def transports(data: DemoData) -> dict[str, httpx.MockTransport]:
    return {
        "shopify": httpx.MockTransport(MockShopify(data.shopify_orders)),
        "recharge": httpx.MockTransport(MockRecharge(data.recharge_subscriptions, data.recharge_charges)),
        "klaviyo": httpx.MockTransport(MockKlaviyo(data.klaviyo_events, data.klaviyo_profiles)),
    }
