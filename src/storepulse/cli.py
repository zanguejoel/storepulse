"""Command line: `storepulse --help`."""

from __future__ import annotations

import logging
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import typer

from storepulse.config import ConfigError, Settings
from storepulse.http import ApiError
from storepulse.reconcile import SEVERITY_ORDER, Reconciliation
from storepulse.reconcile import reconcile as run_checks
from storepulse.reports import REPORTS, Table, plain, run_report
from storepulse.sync import SOURCES, run_sync
from storepulse.warehouse import Warehouse

app = typer.Typer(
    help="StorePulse: sync Shopify, Recharge and Klaviyo into one warehouse, report on it, and check the numbers agree.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def _setup(verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show retry/rate-limit logging.")] = False) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.ERROR, format="%(levelname)s %(message)s")


def _fail(message: str, code: int = 1) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(code)


def render(table: Table, limit: int = 40) -> str:
    rows = [[str(plain(v)) for v in row] for row in table.rows[:limit]]
    widths = [max(len(c), *(len(r[i]) for r in rows)) if rows else len(c) for i, c in enumerate(table.columns)]
    line = lambda cells: "  ".join(cell.ljust(w) for cell, w in zip(cells, widths, strict=True))  # noqa: E731
    out = [line(table.columns), line(["-" * w for w in widths]), *map(line, rows)]
    if len(table.rows) > limit:
        out.append(f"… {len(table.rows) - limit} more rows (use --csv to export everything)")
    return "\n".join(out)


def _local_yesterday(settings: Settings) -> datetime:
    return datetime.now(UTC).astimezone(ZoneInfo(settings.store_timezone)).date() - timedelta(days=1)


@app.command()
def sync(
    source: Annotated[
        list[str] | None, typer.Option("--source", "-s", help="shopify, recharge or klaviyo. Repeatable. Default: all.")
    ] = None,
    full: Annotated[bool, typer.Option(help="Ignore saved progress and re-sync everything.")] = False,
) -> None:
    """Pull new and changed records from each platform into the warehouse."""
    wanted = source or list(SOURCES)
    unknown = set(wanted) - set(SOURCES)
    if unknown:
        _fail(f"Unknown source(s): {', '.join(sorted(unknown))}. Choose from: {', '.join(SOURCES)}.")
    settings = Settings.from_env()
    try:
        with Warehouse(settings.warehouse_path) as wh:
            for result in run_sync(settings, wh, wanted, full=full):
                typer.echo(f"✓ {result.describe()}")
    except (ConfigError, ApiError) as exc:
        _fail(str(exc))


@app.command()
def report(
    name: Annotated[str, typer.Argument(help=f"One of: {', '.join(REPORTS)}")],
    days: Annotated[int, typer.Option(help="How many days back, ending yesterday (store time).")] = 30,
    csv: Annotated[Path | None, typer.Option(help="Also write the full result to this CSV file.")] = None,
) -> None:
    """Run a named report and print it."""
    if name not in REPORTS:
        _fail(f"Unknown report {name!r}. Available:\n" + "\n".join(f"  {k:<20} {v}" for k, v in REPORTS.items()))
    settings = Settings.from_env()
    end = _local_yesterday(settings)
    with Warehouse(settings.warehouse_path) as wh:
        table = run_report(wh.con, name, tz=settings.store_timezone, start=end - timedelta(days=days - 1), end=end)
    typer.echo(render(table))
    if csv:
        typer.echo(f"\nSaved {table.to_csv(csv)}")


@app.command()
def reconcile(
    fail_on: Annotated[
        str, typer.Option(help="Exit with code 2 if any issue is at least this severe: high, medium, low or never.")
    ] = "high",
    csv: Annotated[Path | None, typer.Option(help="Write every issue to this CSV file.")] = None,
) -> None:
    """Check that Shopify, Recharge and Klaviyo agree, and explain any differences."""
    if fail_on not in {*SEVERITY_ORDER, "never"}:
        _fail("--fail-on must be high, medium, low or never.")
    settings = Settings.from_env()
    with Warehouse(settings.warehouse_path) as wh:
        result = run_checks(wh.con, datetime.now(UTC))
    _print_reconciliation(result)
    if csv:
        typer.echo(f"\nSaved {result.table().to_csv(csv)}")
    worst = result.worst()
    if fail_on != "never" and worst and SEVERITY_ORDER[worst] >= SEVERITY_ORDER[fail_on]:
        raise typer.Exit(2)


def _print_reconciliation(result: Reconciliation) -> None:
    for check in result.summary(examples=3):
        mark = "✓" if check["count"] == 0 else "!"
        typer.echo(f"{mark} [{check['severity']:<6}] {check['title']}: {check['count']}")
        for example in check["examples"]:
            typer.echo(f"      - {example}")


@app.command()
def dashboard(
    out: Annotated[Path, typer.Option(help="Where to write the HTML file.")] = Path("out/dashboard.html"),
    open_browser: Annotated[bool, typer.Option("--open", help="Open it in your browser.")] = False,
) -> None:
    """Build the HTML dashboard from the warehouse."""
    from storepulse.exporters.html import render_dashboard
    from storepulse.snapshot import build_snapshot

    settings = Settings.from_env()
    with Warehouse(settings.warehouse_path) as wh:
        snapshot = build_snapshot(wh.con, settings.store_timezone, datetime.now(UTC))
    path = render_dashboard(snapshot, out)
    typer.echo(f"Dashboard written to {path}")
    if open_browser:
        webbrowser.open(path.resolve().as_uri())


@app.command("export-sheets")
def export_sheets() -> None:
    """Write every report to the Google Sheet in GOOGLE_SHEET_ID (one tab each)."""
    from storepulse.exporters.sheets import export_to_sheets
    from storepulse.snapshot import build_snapshot

    settings = Settings.from_env()
    try:
        settings.require("google_sheet_id", "google_service_account_file")
        with Warehouse(settings.warehouse_path) as wh:
            snapshot = build_snapshot(wh.con, settings.store_timezone, datetime.now(UTC))
        tabs = export_to_sheets(snapshot, settings.google_sheet_id, settings.google_service_account_file)
    except ConfigError as exc:
        _fail(str(exc))
    typer.echo(f"Updated tabs: {', '.join(tabs)}")


@app.command()
def demo(
    out: Annotated[Path, typer.Option(help="Folder for the demo warehouse, dashboard and CSVs.")] = Path("demo-output"),
    open_browser: Annotated[bool, typer.Option("--open", help="Open the dashboard when done.")] = False,
) -> None:
    """Run everything against realistic fake APIs. No credentials needed."""
    from storepulse.demo.run import run_demo

    typer.echo("Generating a year of data for a subscription supplement store (with a few planted problems)…\n")
    result = run_demo(out)
    for sync_result in result.sync_results:
        typer.echo(f"✓ synced {sync_result.describe()}")
    typer.echo("")
    _print_reconciliation(result.snapshot.reconciliation)

    found = {c["key"]: c["count"] for c in result.snapshot.reconciliation.summary()}
    caught = sum(found[k] == v for k, v in result.expected_issues.items())
    typer.echo(f"\nPlanted problems caught: {caught}/{len(result.expected_issues)} checks matched exactly.")
    typer.echo(f"Dashboard:   {result.dashboard_path}")
    typer.echo(f"CSV reports: {result.reports_dir}/")
    typer.echo(
        f"Warehouse:   {result.warehouse_path}  (try: WAREHOUSE_PATH={result.warehouse_path} storepulse report mrr --days 365)"
    )
    if open_browser:
        webbrowser.open(result.dashboard_path.resolve().as_uri())
