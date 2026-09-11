"""Write the snapshot to a Google Sheet: one tab per report, rewritten on each run."""

from __future__ import annotations

from typing import Any

from storepulse.config import ConfigError
from storepulse.reports import Table, plain
from storepulse.snapshot import Snapshot


def sheet_tabs(snapshot: Snapshot) -> dict[str, Table]:
    # "Summary" and "Reconciliation" are read by the Apps Script daily digest. Keep their columns stable.
    return {
        "Summary": snapshot.summary_table(),
        "Reconciliation": snapshot.reconciliation.table(),
        "Daily Sales": snapshot.tables["daily_sales"],
        "MRR": snapshot.tables["mrr"],
        "Cohorts": snapshot.tables["cohort_retention"],
        "Products": snapshot.tables["product_performance"],
        "Revenue by System": snapshot.tables["revenue_by_system"],
    }


def export_to_sheets(snapshot: Snapshot, sheet_id: str, credentials_file: str | None = None, client: Any = None) -> list[str]:
    """`client` is a gspread client, or any object with the same small interface (used in tests)."""
    if client is None:
        try:
            import gspread
        except ImportError as exc:
            raise ConfigError("Google Sheets export needs the optional extra: `uv sync --extra sheets`.") from exc
        if not credentials_file:
            raise ConfigError("Set GOOGLE_SERVICE_ACCOUNT_FILE to the service account JSON key.")
        client = gspread.service_account(filename=credentials_file)

    book = client.open_by_key(sheet_id)
    existing = {worksheet.title: worksheet for worksheet in book.worksheets()}
    written = []
    for title, table in sheet_tabs(snapshot).items():
        values = [table.columns, *[[plain(v) for v in row] for row in table.rows]]
        worksheet = existing.get(title) or book.add_worksheet(
            title=title, rows=max(len(values), 10), cols=max(len(table.columns), 5)
        )
        worksheet.clear()
        worksheet.update(values=values, range_name="A1")
        written.append(title)
    return written
