"""`storepulse demo`: the whole pipeline end to end against the mock APIs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from storepulse.config import Settings
from storepulse.demo.generator import generate
from storepulse.demo.mock_apis import transports
from storepulse.exporters.html import render_dashboard
from storepulse.snapshot import Snapshot, build_snapshot
from storepulse.sync import SyncResult, run_sync
from storepulse.warehouse import Warehouse

DEMO_SETTINGS = Settings(
    store_timezone="America/Toronto",
    shopify_store="demo-store",
    shopify_token="demo-shopify-token",
    recharge_token="demo-recharge-token",
    klaviyo_api_key="pk_demo",
)


@dataclass
class DemoResult:
    warehouse_path: Path
    dashboard_path: Path
    reports_dir: Path
    sync_results: list[SyncResult]
    snapshot: Snapshot
    expected_issues: dict[str, int]
    rate_limit_waits: list[float]


def run_demo(out_dir: Path, as_of: datetime | None = None) -> DemoResult:
    data = generate(as_of)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "demo.duckdb"
    db_path.unlink(missing_ok=True)

    waits: list[float] = []  # the mocks rate-limit us once each; record the waits instead of sleeping
    with Warehouse(db_path) as wh:
        results = run_sync(DEMO_SETTINGS, wh, transports=transports(data), sleep=waits.append)
        snapshot = build_snapshot(wh.con, DEMO_SETTINGS.store_timezone, data.as_of, demo=True)

    dashboard = render_dashboard(snapshot, out_dir / "dashboard.html")
    reports_dir = out_dir / "reports"
    for name, table in snapshot.tables.items():
        table.to_csv(reports_dir / f"{name}.csv")
    snapshot.summary_table().to_csv(reports_dir / "summary.csv")
    snapshot.reconciliation.table().to_csv(reports_dir / "reconciliation.csv")

    return DemoResult(db_path, dashboard, reports_dir, results, snapshot, data.expected_issues, waits)
