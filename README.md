# StorePulse

**Sync Shopify, Recharge and Klaviyo into one warehouse, report on it, and check the numbers agree.**

Python · DuckDB/SQL · Node.js · Google Apps Script · Google Sheets · GitHub Actions

![StorePulse dashboard](docs/screenshots/dashboard.png)

## The problem

A subscription e-commerce brand typically runs three systems:

- **Shopify** holds orders.
- **Recharge** bills subscriptions.
- **Klaviyo** records purchases for email flows.

Ask each one "what did we sell yesterday?" and you get three different answers. Some of the
differences are harmless (tax, time zones). Some mean a customer was charged and nothing
shipped.

StorePulse pulls all three into one local database and produces the reports the business
actually uses: sales, MRR, churn, cohort retention and products. Every morning it also runs
a set of **reconciliation checks** that find the records where the systems disagree, and
explains each one in plain English.

## Try it (no credentials needed)

```bash
uv run storepulse demo --open
```

This generates a year of realistic data for a fictional supplement store, including
**planted problems** across the three systems. It then runs the whole pipeline against
mock versions of the three APIs:

- the real Shopify, Recharge and Klaviyo clients, pagination and rate limits included
- a local DuckDB warehouse
- every SQL report
- all reconciliation checks
- the HTML dashboard and CSV exports

Every planted problem is caught, and the test suite enforces that the counts are exact.

```
✓ synced shopify.orders: 2,728 rows (full history, waited out 1 rate limit)
✓ synced recharge.subscriptions: 300 rows (full history, waited out 1 rate limit)
✓ synced recharge.charges: 1,253 rows (full history)
✓ synced klaviyo.placed_orders: 2,714 rows (full history, waited out 1 rate limit)

! [high  ] Recharge charge with no Shopify order: 3
      - Recharge charge 91000107 (leo.wilson20@example.com) for $40.67 on Nov 10, 2025 has no Shopify order …
! [high  ] Recharge and Shopify disagree on the amount: 4
      - Recharge charge 91000029 is $4.99 more than Shopify order #1740 ($60.91 vs $55.92)
! [medium] Order never reached Klaviyo: 12
…
Planted problems caught: 7/7 checks matched exactly.
```

![Reconciliation checks](docs/screenshots/reconciliation.png)

## What's in the box

| Command | What it does |
| --- | --- |
| `storepulse sync` | Incremental sync of Shopify orders, Recharge subscriptions and charges, and Klaviyo "Placed Order" events |
| `storepulse report <name>` | Prints a report: `daily_sales`, `mrr`, `cohort_retention`, `product_performance`, `revenue_by_system` (`--csv` to export) |
| `storepulse reconcile` | Runs the cross-system checks. Exits with code 2 on high-priority issues, so cron or CI can alert on it |
| `storepulse dashboard` | Writes a self-contained HTML dashboard |
| `storepulse export-sheets` | Writes every report to a Google Sheet, one tab each |
| `storepulse demo` | All of the above against the mock APIs |

Also in the repo:

- **`webhooks/`:** a zero-dependency Node.js receiver for Shopify and Recharge webhooks. It
  verifies signatures in constant time, deduplicates retried deliveries and writes each event
  as a JSON line.
- **`apps-script/`:** a Google Apps Script bound to the reporting sheet. It emails a short
  daily digest built from the Summary and Reconciliation tabs, with ⚠️ in the subject when
  something needs attention. It also adds a `=PCT_CHANGE()` formula.

![Retention and products](docs/screenshots/retention-products.png)

## How it works

```mermaid
flowchart LR
    S[Shopify<br/>GraphQL] --> C
    R[Recharge<br/>REST 2021-11] --> C
    K[Klaviyo<br/>JSON:API] --> C
    C["API clients<br/>pagination · rate limits · retries"] --> W[("DuckDB warehouse<br/>upserts + watermarks")]
    W --> Q["SQL reports"]
    W --> X["Reconciliation checks"]
    Q --> D["HTML dashboard"]
    X --> D
    Q --> G["Google Sheet"]
    X --> G
    G --> A["Apps Script<br/>daily email"]
    WH["Webhook receiver<br/>(Node)"] -. near-real-time events .-> W
```

Decisions worth knowing about:

- **The SQL lives in `.sql` files**, one per report ([`src/storepulse/sql/`](src/storepulse/sql)), so an
  analyst can read, review and change it without touching Python. It's portable enough to run on
  BigQuery with small changes.
- **Money is `Decimal` in Python and `DECIMAL(12,2)` in SQL.** Totals add up to the cent.
- **Days are store-local.** Timestamps are stored in UTC and converted in SQL. An 11pm order
  counts on the day it was placed; there's a test for exactly that.
- **Sync is incremental and safe to re-run.** Watermarks plus a 10-minute overlap and upserts
  keyed by ID mean nothing is missed and nothing is duplicated.
- **Every API gotcha is handled explicitly:**
  - Shopify's `gid://` IDs vs the numeric IDs Recharge and Klaviyo use
  - Shopify signals its rate limit with a 200 response, not a 429
  - Recharge rejects filters sent alongside a cursor
  - Klaviyo's absolute pagination links
  - expired subscriptions with no cancellation date
  - [integration-notes.md](docs/integration-notes.md) covers each one.
- **Checks explain themselves.** Each is one SQL query plus a paragraph for the ops team on what
  it means and what to do, which the dashboard and the email both show. The full guide is in
  [runbook.md](docs/runbook.md).

Every metric is defined in plain English in [metrics.md](docs/metrics.md).

## Connecting a real store

1. Copy `.env.example` to `.env` and add the three API tokens. The file says which scopes
   each one needs.
2. Run `uv run storepulse sync`. The first run pulls full history; later runs only pull changes.
3. Schedule it:

```bash
# every morning at 6: sync, refresh the sheet, and alert if anything is high priority
0 6 * * * cd /opt/storepulse && uv run storepulse sync && uv run storepulse export-sheets \
          && uv run storepulse reconcile --fail-on high || ./notify-slack.sh
```

For the Google Sheet:

- **Install the extra:** `uv sync --extra sheets`.
- **Share access:** share the sheet with a service account (as an editor), then set
  `GOOGLE_SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_FILE`.
- **Daily email:** paste `apps-script/Code.js` into *Extensions → Apps Script*, set the
  `DIGEST_RECIPIENTS` script property, then click **StorePulse → Schedule daily digest**.

For webhooks: `SHOPIFY_WEBHOOK_SECRET=… RECHARGE_CLIENT_SECRET=… npm run webhooks`.

## Tests

```bash
uv run pytest         # 39 tests: clients, sync, every report, every check, end-to-end demo, CLI
npm test              # 13 tests: webhook signatures and dedup, Apps Script digest (run in a Node VM)
uv run ruff check .
```

- **Reports:** the report tests use small hand-built datasets with expected values worked out
  by hand, including the time-zone boundary, refunds, and MRR for weekly and bi-monthly plans.
- **Mocks:** the mock APIs enforce the real contracts, including auth headers, pagination
  rules and rate limiting.
- **CI:** [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs lint, both test suites
  and the demo on every push.

## Layout

```
src/storepulse/
├── sources/        shopify.py · recharge.py · klaviyo.py (API clients + normalisation)
├── http.py         retries, Retry-After, backoff, readable errors
├── warehouse.py    DuckDB schema, upserts, watermarks
├── sync.py         incremental sync
├── sql/            one file per report + schema.sql
├── reconcile.py    cross-system checks with plain-English explanations
├── snapshot.py     KPIs shared by the dashboard, the sheet and the digest
├── exporters/      HTML dashboard (Jinja + Chart.js) and Google Sheets
├── demo/           fake-data generator and mock APIs
└── cli.py
webhooks/           Node.js webhook receiver (no dependencies)
apps-script/        Google Apps Script daily digest
docs/               runbook (ops team) · metrics · integration notes
```

## Built with AI, verified by tests

I used Claude as a pair programmer throughout. Nothing was taken on trust:

- **Hand-checked numbers:** every SQL report is pinned by tests whose expected values were
  worked out by hand.
- **Real API contracts:** the mock APIs enforce each API's rules, so a client that breaks
  one fails the tests.
- **Planted problems:** the demo only passes if every planted problem is found exactly.
