"""Render the snapshot as a single self-contained HTML dashboard."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from storepulse.snapshot import Snapshot


def _money(value: Any, cents: bool = False) -> str:
    if value is None or value == "":
        return "—"
    return f"${Decimal(str(value)):,.2f}" if cents else f"${Decimal(str(value)):,.0f}"


def _percent(value: Any) -> str:
    return "—" if value is None else f"{float(value):.1f}%"


def _count(value: Any) -> str:
    return "—" if value is None else f"{int(value):,}"


def _format(value: Any, kind: str) -> str:
    return {"money": _money, "percent": _percent, "count": _count}.get(kind, str)(value)


def _environment() -> Environment:
    env = Environment(loader=PackageLoader("storepulse", "templates"), autoescape=select_autoescape(["html", "j2"]))
    env.filters.update(money=_money, percent=_percent, count=_count, fmt=_format)
    return env


def dashboard_context(snapshot: Snapshot) -> dict[str, Any]:
    daily = snapshot.tables["daily_sales"].records()
    mrr = snapshot.tables["mrr"].records()

    cohorts: dict[str, dict[int, float]] = {}
    sizes: dict[str, int] = {}
    for row in snapshot.tables["cohort_retention"].records():
        label = f"{row['cohort']:%b %Y}"
        cohorts.setdefault(label, {})[row["months_since"]] = float(row["retention_pct"])
        sizes[label] = row["cohort_size"]

    return {
        "snapshot": snapshot,
        "metrics": {m.metric: m for m in snapshot.metrics},
        "sales_chart": {
            "labels": [f"{r['day']:%b %d}" for r in daily],
            "subscription": [float(r["subscription_sales"]) for r in daily],
            "one_time": [float(r["net_sales"] - r["subscription_sales"]) for r in daily],
        },
        "mrr_chart": {
            "labels": [f"{r['month']:%b %y}" for r in mrr],
            "mrr": [float(r["mrr"]) for r in mrr],
            "active": [r["active_subscriptions"] for r in mrr],
        },
        "cohorts": [{"label": k, "size": sizes[k], "cells": v} for k, v in cohorts.items()],
        "products": snapshot.tables["product_performance"].records()[:8],
        "by_system": snapshot.tables["revenue_by_system"].records(),
        "checks": snapshot.reconciliation.summary(),
        "generated_at": datetime.now(UTC),
    }


def render_dashboard(snapshot: Snapshot, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    html = _environment().get_template("dashboard.html.j2").render(**dashboard_context(snapshot))
    path.write_text(html, encoding="utf-8")
    return path
