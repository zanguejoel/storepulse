"""A local DuckDB file that holds a clean copy of every source, ready for SQL."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from importlib.resources import files
from itertools import batched
from pathlib import Path
from typing import Any

import duckdb

# Tables upserted by primary key. Names are internal constants, never user input.
KEYED_TABLES = {
    "shopify_orders": ("id",),
    "recharge_subscriptions": ("id",),
    "recharge_charges": ("id",),
    "klaviyo_events": ("id",),
}
CHUNK = 400  # rows per INSERT statement


class Warehouse:
    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path))
        self.con.execute("SET TimeZone = 'UTC'")
        self.con.execute(files("storepulse").joinpath("sql/schema.sql").read_text())

    def __enter__(self) -> Warehouse:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.con.close()

    # --- writes ----------------------------------------------------------------------

    def upsert(self, table: str, rows: Iterable[Mapping[str, Any]]) -> int:
        """Insert or replace rows by primary key. Re-running a sync never creates duplicates."""
        keys = KEYED_TABLES[table]
        # Last write wins within a batch; DuckDB rejects a key appearing twice in one statement.
        latest = {tuple(row[k] for k in keys): row for row in rows}
        self._insert(table, list(latest.values()), replace=True)
        return len(latest)

    def upsert_orders(self, orders: Sequence[Mapping[str, Any]]) -> int:
        """Orders plus their line items, atomically. An edited order's old line items are replaced."""
        headers = [{k: v for k, v in order.items() if k != "line_items"} for order in orders]
        items = [item for order in orders for item in order.get("line_items", [])]
        order_ids = list({order["id"] for order in orders})

        self.con.begin()
        try:
            count = self.upsert("shopify_orders", headers)
            for chunk in batched(order_ids, CHUNK):
                self.con.execute(f"DELETE FROM shopify_line_items WHERE order_id IN ({', '.join('?' * len(chunk))})", list(chunk))
            self._insert("shopify_line_items", items, replace=False)
            self.con.commit()
        except Exception:
            self.con.rollback()
            raise
        return count

    def upsert_subscriptions(self, rows: Sequence[Mapping[str, Any]]) -> int:
        return self.upsert("recharge_subscriptions", rows)

    def upsert_charges(self, rows: Sequence[Mapping[str, Any]]) -> int:
        return self.upsert("recharge_charges", rows)

    def upsert_events(self, rows: Sequence[Mapping[str, Any]]) -> int:
        return self.upsert("klaviyo_events", rows)

    def _insert(self, table: str, rows: list[Mapping[str, Any]], *, replace: bool) -> None:
        if not rows:
            return
        columns = list(rows[0].keys())
        row_sql = f"({', '.join('?' * len(columns))})"
        verb = "INSERT OR REPLACE" if replace else "INSERT"
        for chunk in batched(rows, CHUNK):
            self.con.execute(
                f"{verb} INTO {table} ({', '.join(columns)}) VALUES {', '.join([row_sql] * len(chunk))}",
                [row[column] for row in chunk for column in columns],
            )

    # --- sync bookkeeping ------------------------------------------------------------

    def watermark(self, source: str, resource: str) -> datetime | None:
        row = self.con.execute(
            "SELECT watermark FROM sync_state WHERE source = ? AND resource = ?", [source, resource]
        ).fetchone()
        return row[0] if row else None

    def save_watermark(self, source: str, resource: str, watermark: datetime | None, rows: int) -> None:
        self.con.execute("INSERT OR REPLACE INTO sync_state VALUES (?, ?, ?, now(), ?)", [source, resource, watermark, rows])

    def counts(self) -> dict[str, int]:
        tables = [*KEYED_TABLES, "shopify_line_items"]
        return {t: self.con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables}
