"""Named SQL reports. Each lives in its own .sql file, so it can be read and reviewed on its own."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from typing import Any

import duckdb

REPORTS = {
    "daily_sales": "Orders, sales, refunds and new customers per day (store time zone).",
    "mrr": "Monthly recurring revenue, active subscriptions and churn, by month.",
    "cohort_retention": "Share of each month's new subscribers still subscribed N months later.",
    "product_performance": "Units, revenue, subscription share and refunds by SKU.",
    "revenue_by_system": "The same days' revenue as Shopify, Recharge and Klaviyo each report it.",
}

PARAM = re.compile(r"\$([a-z_]+)")


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[tuple]

    def records(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, row, strict=True)) for row in self.rows]

    def column(self, name: str) -> list[Any]:
        index = self.columns.index(name)
        return [row[index] for row in self.rows]

    def to_csv(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(self.columns)
            writer.writerows([plain(v) for v in row] for row in self.rows)
        return path


def plain(value: Any) -> Any:
    """Make a value safe for CSV / JSON / Google Sheets."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def run_sql(con: duckdb.DuckDBPyConnection, name: str, sql: str, params: dict[str, Any]) -> Table:
    wanted = set(PARAM.findall(sql))
    missing = wanted - params.keys()
    if missing:
        raise ValueError(f"{name} needs parameter(s): {', '.join(sorted(missing))}")
    # DuckDB rejects unused named parameters, so pass exactly the ones the SQL uses.
    cursor = con.execute(sql, {k: params[k] for k in wanted}) if wanted else con.execute(sql)
    return Table(name, [d[0] for d in cursor.description], cursor.fetchall())


def run_report(con: duckdb.DuckDBPyConnection, name: str, **params: Any) -> Table:
    if name not in REPORTS:
        raise KeyError(f"Unknown report {name!r}. Available: {', '.join(REPORTS)}")
    sql = files("storepulse").joinpath(f"sql/{name}.sql").read_text()
    return run_sql(con, name, sql, params)
