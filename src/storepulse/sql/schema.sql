-- All timestamps are stored in UTC. Reports convert to the store's time zone.
-- Money is DECIMAL, never FLOAT, so totals add up to the cent.

CREATE TABLE IF NOT EXISTS shopify_orders (
    id               VARCHAR PRIMARY KEY,   -- numeric order id, as Recharge and Klaviyo reference it
    name             VARCHAR,               -- "#1001"
    email            VARCHAR,
    customer_id      VARCHAR,
    created_at       TIMESTAMPTZ NOT NULL,
    processed_at     TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL,
    cancelled_at     TIMESTAMPTZ,
    financial_status VARCHAR,
    currency         VARCHAR,
    source_name      VARCHAR,
    tags             VARCHAR,
    is_test          BOOLEAN NOT NULL DEFAULT false,
    is_subscription  BOOLEAN NOT NULL DEFAULT false,
    subtotal         DECIMAL(12, 2),        -- line items after discounts, before shipping and tax
    total_discounts  DECIMAL(12, 2),
    total_tax        DECIMAL(12, 2),
    total_shipping   DECIMAL(12, 2),
    total_price      DECIMAL(12, 2),        -- what the customer paid at checkout
    total_refunded   DECIMAL(12, 2)
);

-- Replaced wholesale whenever its order changes, so no primary key is needed.
CREATE TABLE IF NOT EXISTS shopify_line_items (
    id             VARCHAR NOT NULL,
    order_id       VARCHAR NOT NULL,
    sku            VARCHAR,
    title          VARCHAR,
    quantity       INTEGER,
    unit_price     DECIMAL(12, 2),
    total_discount DECIMAL(12, 2)
);

CREATE TABLE IF NOT EXISTS recharge_subscriptions (
    id                  VARCHAR PRIMARY KEY,
    customer_id         VARCHAR,
    status              VARCHAR,            -- active / cancelled / expired
    product_title       VARCHAR,
    sku                 VARCHAR,
    price               DECIMAL(12, 2),
    quantity            INTEGER,
    interval_unit       VARCHAR,            -- day / week / month
    interval_frequency  INTEGER,
    created_at          TIMESTAMPTZ NOT NULL,
    cancelled_at        TIMESTAMPTZ,
    ended_at            TIMESTAMPTZ,        -- cancelled_at, or updated_at for expired subscriptions
    cancellation_reason VARCHAR,
    updated_at          TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS recharge_charges (
    id               VARCHAR PRIMARY KEY,
    customer_id      VARCHAR,
    email            VARCHAR,
    status           VARCHAR,               -- success / error / queued / skipped / refunded
    total_price      DECIMAL(12, 2),
    processed_at     TIMESTAMPTZ,
    scheduled_at     TIMESTAMPTZ,
    shopify_order_id VARCHAR,               -- joins to shopify_orders.id
    updated_at       TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS klaviyo_events (
    id          VARCHAR PRIMARY KEY,
    email       VARCHAR,
    occurred_at TIMESTAMPTZ NOT NULL,
    value       DECIMAL(12, 2),
    order_id    VARCHAR                     -- joins to shopify_orders.id
);

CREATE TABLE IF NOT EXISTS sync_state (
    source      VARCHAR NOT NULL,
    resource    VARCHAR NOT NULL,
    watermark   TIMESTAMPTZ,                -- newest updated_at / occurred_at seen so far
    last_run_at TIMESTAMPTZ,
    rows_synced BIGINT,
    PRIMARY KEY (source, resource)
);
