"""Incremental sync: fetch only what changed since last time, then upsert it."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import batched
from typing import Any

import httpx

from storepulse.config import Settings
from storepulse.sources.klaviyo import KlaviyoClient
from storepulse.sources.recharge import RechargeClient
from storepulse.sources.shopify import ShopifyClient
from storepulse.warehouse import Warehouse

SOURCES = ("shopify", "recharge", "klaviyo")
LOOKBACK = timedelta(minutes=10)
BATCH_SIZE = 500


@dataclass(frozen=True)
class SyncResult:
    source: str
    resource: str
    rows: int
    since: datetime | None
    watermark: datetime | None
    retries: int = 0

    def describe(self) -> str:
        scope = f"changed since {self.since:%Y-%m-%d %H:%M} UTC" if self.since else "full history"
        retries = f", waited out {self.retries} rate limit{'s' if self.retries != 1 else ''}" if self.retries else ""
        return f"{self.source}.{self.resource}: {self.rows:,} rows ({scope}{retries})"


def _incremental(
    wh: Warehouse,
    source: str,
    resource: str,
    fetch: Callable[[datetime | None], Iterable[Mapping[str, Any]]],
    write: Callable[[list], int],
    stamp: str,
    full: bool,
) -> SyncResult:
    previous = None if full else wh.watermark(source, resource)
    # Re-read a small overlap so records updated while the previous run was in flight are
    # not missed. Upserts make reading a row twice harmless.
    since = previous - LOOKBACK if previous else None

    rows, newest = 0, previous
    for batch in batched(fetch(since), BATCH_SIZE):
        write(list(batch))
        rows += len(batch)
        latest = max(row[stamp] for row in batch)
        newest = latest if newest is None else max(newest, latest)

    # The watermark only moves once everything is written: a crash mid-run means the next
    # run starts from the old watermark and redoes the work, never skips it.
    wh.save_watermark(source, resource, newest, rows)
    return SyncResult(source, resource, rows, since, newest)


def _counting_retries(api, run: Callable[[], SyncResult]) -> SyncResult:
    before = api.retries
    result = run()
    return replace(result, retries=api.retries - before)


def sync_shopify(client: ShopifyClient, wh: Warehouse, full: bool = False) -> SyncResult:
    return _counting_retries(
        client.api,
        lambda: _incremental(wh, "shopify", "orders", client.iter_orders, wh.upsert_orders, "updated_at", full),
    )


def sync_recharge(client: RechargeClient, wh: Warehouse, full: bool = False) -> list[SyncResult]:
    return [
        _counting_retries(
            client.api,
            lambda: _incremental(
                wh, "recharge", "subscriptions", client.iter_subscriptions, wh.upsert_subscriptions, "updated_at", full
            ),
        ),
        _counting_retries(
            client.api,
            lambda: _incremental(wh, "recharge", "charges", client.iter_charges, wh.upsert_charges, "updated_at", full),
        ),
    ]


def sync_klaviyo(client: KlaviyoClient, wh: Warehouse, metric_name: str = "Placed Order", full: bool = False) -> SyncResult:
    def run() -> SyncResult:
        metric_id = client.find_metric_id(metric_name)
        return _incremental(
            wh,
            "klaviyo",
            "placed_orders",
            lambda since: client.iter_placed_orders(metric_id, since),
            wh.upsert_events,
            "occurred_at",
            full,
        )

    return _counting_retries(client.api, run)


def run_sync(
    settings: Settings,
    wh: Warehouse,
    sources: Iterable[str] = SOURCES,
    *,
    full: bool = False,
    transports: Mapping[str, httpx.BaseTransport] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[SyncResult]:
    transports = transports or {}
    sources = set(sources)
    results: list[SyncResult] = []

    if "shopify" in sources:
        settings.require("shopify_store", "shopify_token")
        client = ShopifyClient(
            settings.shopify_store,
            settings.shopify_token,
            settings.shopify_api_version,
            transport=transports.get("shopify"),
            sleep=sleep,
        )
        results.append(sync_shopify(client, wh, full))

    if "recharge" in sources:
        settings.require("recharge_token")
        client = RechargeClient(settings.recharge_token, transport=transports.get("recharge"), sleep=sleep)
        results.extend(sync_recharge(client, wh, full))

    if "klaviyo" in sources:
        settings.require("klaviyo_api_key")
        client = KlaviyoClient(settings.klaviyo_api_key, transport=transports.get("klaviyo"), sleep=sleep)
        results.append(sync_klaviyo(client, wh, settings.klaviyo_placed_order_metric, full))

    return results
