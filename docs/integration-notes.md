# Integration notes

The details of each API that commonly cause broken syncs or numbers that don't match, and
how StorePulse handles them. Each one is covered by a test.

## Shopify (Admin GraphQL API, `2025-07`)

- **IDs differ between systems.** GraphQL returns `gid://shopify/Order/6100000000123`, but
  Recharge (`external_order_id.ecommerce`) and Klaviyo (`$event_id`) use the bare number.
  Every join depends on converting it first: `sources/shopify.py::numeric_id`.
- **Rate limiting doesn't return 429.** Shopify's GraphQL limit is based on query cost. When
  it's exceeded you get HTTP 200 with `errors[].extensions.code == "THROTTLED"`, so generic
  retry code never notices.
  - The client reads `extensions.cost.throttleStatus` and waits exactly
    `(requested cost − available) ÷ restore rate` seconds.
  - It also paces itself before the bucket runs dry.
- **Incremental sync uses `updated_at`, not `created_at`.** Refunds, cancellations and edits
  change old orders. Only an `updated_at` filter (`query: "updated_at:>='…'"`) picks them up.
- **Line items are paginated too.** The query fetches up to 50 per order. If there are more,
  a warning is logged, so a truncated order is never silent.
- **Money comes as strings.** Amounts are parsed into `Decimal`, never `float`.

## Recharge (API version `2021-11`)

- **The version header is required.** Without `X-Recharge-Version: 2021-11` you get the legacy
  API, with different field names.
- **Cursor pagination has a trap.** Once you pass `cursor`, you must *not* resend filters like
  `updated_at_min`: the API rejects the request, because the cursor already encodes them. The
  mock API enforces the same rule, so a regression fails the tests.
- **Expired subscriptions have no `cancelled_at`.** They're given an end date from `updated_at`,
  otherwise MRR would count them forever.
- **Interval units vary.** Values like `"months"` and `"month"` both occur, as do integers
  and strings for frequency. Both are normalised.
- **Failed charges never create orders.** Only `status = 'success'` charges are expected to
  have a Shopify order.

## Klaviyo (JSON:API, revision `2025-07-15`)

- **The `revision` header is mandatory** and pins the response format.
- **Pagination follows `links.next`.** It's an absolute URL that already includes the filters
  and `page[cursor]`, so the client sends no extra params on later pages.
- **Profile emails come via `include=profile`.** They're returned in `included`, not on the
  event itself, and joined in memory.
- **The metric ID isn't the metric name.** The client looks up "Placed Order" by name, so a
  store only has to configure the name (`KLAVIYO_PLACED_ORDER_METRIC`).
- **Duplicates happen.** Two integrations can both send "Placed Order". Events are stored as
  received, and duplicates are *reported* rather than silently merged, because the fix belongs
  at the source.

## Shared behaviour (`storepulse/http.py`)

- **Retries:** 429s and 5xx responses are retried, honouring `Retry-After` (seconds or
  HTTP-date), otherwise with exponential backoff. Network errors are retried too.
- **Readable errors:** 4xx errors fail immediately with a hint (401 → check the token,
  403 → check scopes).
- **Testable waits:** the sleep function is injected, so the tests and the demo exercise
  every wait without actually sleeping.

## Sync safety (`storepulse/sync.py`)

- **Watermarks:** each resource stores the newest `updated_at` it has seen. The next run
  asks for changes since then, **minus a 10-minute overlap**, to catch records written while
  the previous run was in flight.
- **Upserts:** every write is keyed by ID, so re-reading the overlap (or re-running a failed
  sync) never creates duplicates.
- **Crash safety:** the watermark only advances after everything is written. A crash midway
  means the next run redoes the work instead of skipping it.

## Webhooks (`webhooks/`)

- **Signatures differ.**
  - Shopify: base64 HMAC-SHA256 of the raw body.
  - Recharge: hex SHA-256 of `client_secret + body` (a plain hash, not an HMAC).
  - Both are verified against the **raw bytes**, with a constant-time comparison.
- **Retries resend the same delivery.** Shopify retries with the same
  `X-Shopify-Webhook-Id`, which is deduplicated.
- **Webhooks can be missed**, which is why the scheduled sync stays the source of truth.
  Webhooks are for speed; the sync and the reconciliation catch whatever they miss.
