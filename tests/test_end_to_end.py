"""The whole pipeline against the mock APIs, like `storepulse demo` runs it."""

from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from storepulse.cli import app
from storepulse.demo.generator import generate
from storepulse.demo.mock_apis import transports
from storepulse.demo.run import DEMO_SETTINGS, run_demo
from storepulse.exporters.sheets import export_to_sheets
from storepulse.sync import run_sync
from storepulse.warehouse import Warehouse

AS_OF = datetime(2026, 9, 10, 12, tzinfo=UTC)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return run_demo(tmp_path_factory.mktemp("demo"), AS_OF)


def test_every_planted_problem_is_found_exactly(demo):
    found = {c["key"]: c["count"] for c in demo.snapshot.reconciliation.summary()}

    assert found == demo.expected_issues


def test_sync_pulls_everything_and_handles_each_rate_limit(demo):
    rows = {f"{r.source}.{r.resource}": r.rows for r in demo.sync_results}
    data = generate(AS_OF)

    assert rows == {
        "shopify.orders": len(data.shopify_orders),
        "recharge.subscriptions": len(data.recharge_subscriptions),
        "recharge.charges": len(data.recharge_charges),
        "klaviyo.placed_orders": len(data.klaviyo_events),
    }
    assert len(demo.rate_limit_waits) == 3  # one each from Shopify, Recharge and Klaviyo


def test_re_running_sync_is_incremental_and_idempotent(demo):
    data = generate(AS_OF)
    with Warehouse(demo.warehouse_path) as wh:
        before = wh.counts()
        results = run_sync(DEMO_SETTINGS, wh, transports=transports(data), sleep=lambda _: None)
        after = wh.counts()

    assert before == after
    assert all(r.since is not None for r in results)
    assert sum(r.rows for r in results) < 50  # only the lookback overlap is re-read


def test_outputs_are_written(demo):
    html = demo.dashboard_path.read_text()

    assert "Monthly recurring revenue" in html
    assert "Recharge charge with no Shopify order" in html
    assert {p.name for p in demo.reports_dir.iterdir()} >= {"daily_sales.csv", "mrr.csv", "reconciliation.csv", "summary.csv"}
    assert demo.snapshot.metric("mrr").value > 0


class FakeWorksheet:
    def __init__(self, title):
        self.title, self.values = title, None

    def clear(self):
        self.values = None

    def update(self, values, range_name):
        assert range_name == "A1"
        self.values = values


class FakeBook:
    def __init__(self):
        self.sheets = {"Summary": FakeWorksheet("Summary")}

    def worksheets(self):
        return list(self.sheets.values())

    def add_worksheet(self, title, rows, cols):
        self.sheets[title] = FakeWorksheet(title)
        return self.sheets[title]


def test_sheets_export_writes_plain_values_to_one_tab_per_report(demo):
    book = FakeBook()
    client = type("Client", (), {"open_by_key": lambda self, key: book})()

    tabs = export_to_sheets(demo.snapshot, "sheet-id", client=client)

    assert tabs[:2] == ["Summary", "Reconciliation"]
    summary = book.sheets["Summary"].values
    assert summary[0] == ["metric", "label", "value", "previous", "change_pct", "format"]
    assert all(type(v).__name__ != "Decimal" for row in summary for v in row)
    assert len(book.sheets["Reconciliation"].values) == 1 + sum(demo.expected_issues.values())


def test_cli_report_and_reconcile_exit_codes(demo, monkeypatch):
    monkeypatch.setenv("WAREHOUSE_PATH", str(demo.warehouse_path))
    runner = CliRunner()

    report = runner.invoke(app, ["report", "mrr", "--days", "365"])
    checks = runner.invoke(app, ["reconcile"])
    lenient = runner.invoke(app, ["reconcile", "--fail-on", "never"])

    assert report.exit_code == 0 and "active_subscriptions" in report.output
    assert checks.exit_code == 2  # high-priority issues exist: useful for cron/CI alerting
    assert lenient.exit_code == 0
    assert "Recharge charge with no Shopify order: 3" in checks.output


def test_cli_rejects_unknown_sources_and_reports():
    runner = CliRunner()

    assert runner.invoke(app, ["sync", "--source", "stripe"]).exit_code == 1
    assert "Available" in runner.invoke(app, ["report", "nope"]).output
