'use strict';

const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { createServer, MAX_BODY_BYTES } = require('../src/server');

const SECRETS = { shopify: 'shpss_test', recharge: 'rc_test' };

async function withServer(fn) {
    const outDir = fs.mkdtempSync(path.join(os.tmpdir(), 'webhooks-'));
    const server = createServer({ secrets: SECRETS, outDir, now: () => new Date('2026-09-11T14:00:00Z') });
    await new Promise((resolve) => server.listen(0, resolve));
    const base = `http://127.0.0.1:${server.address().port}`;
    try {
        await fn(base, outDir);
    } finally {
        await new Promise((resolve) => server.close(resolve));
        fs.rmSync(outDir, { recursive: true, force: true });
    }
}

function shopifyPost(base, payload, { webhookId = 'wh-1', secret = SECRETS.shopify } = {}) {
    const body = JSON.stringify(payload);
    return fetch(`${base}/webhooks/shopify`, {
        method: 'POST',
        body,
        headers: {
            'Content-Type': 'application/json',
            'X-Shopify-Topic': 'orders/create',
            'X-Shopify-Webhook-Id': webhookId,
            'X-Shopify-Hmac-Sha256': crypto.createHmac('sha256', secret).update(body).digest('base64'),
        },
    });
}

const lines = (outDir) => fs.readFileSync(path.join(outDir, '2026-09-11.jsonl'), 'utf8').trim().split('\n').map(JSON.parse);

test('stores a verified Shopify webhook as a JSON line', () =>
    withServer(async (base, outDir) => {
        const res = await shopifyPost(base, { id: 6100000000123 });

        assert.equal(res.status, 200);
        const [event] = lines(outDir);
        assert.equal(event.source, 'shopify');
        assert.equal(event.topic, 'orders/create');
        assert.equal(event.payload.id, 6100000000123);
    }));

test('rejects a bad signature with 401 and writes nothing', () =>
    withServer(async (base, outDir) => {
        const res = await shopifyPost(base, { id: 1 }, { secret: 'attacker' });

        assert.equal(res.status, 401);
        assert.equal(fs.existsSync(path.join(outDir, '2026-09-11.jsonl')), false);
    }));

test('a retried delivery (same webhook id) is acknowledged but stored once', () =>
    withServer(async (base, outDir) => {
        await shopifyPost(base, { id: 1 }, { webhookId: 'retry-me' });
        const second = await shopifyPost(base, { id: 1 }, { webhookId: 'retry-me' });

        assert.deepEqual(await second.json(), { ok: true, duplicate: true });
        assert.equal(lines(outDir).length, 1);
    }));

test('verifies Recharge webhooks with its sha256(secret + body) scheme', () =>
    withServer(async (base, outDir) => {
        const body = JSON.stringify({ charge: { id: 91000001, status: 'success' } });
        const res = await fetch(`${base}/webhooks/recharge`, {
            method: 'POST',
            body,
            headers: {
                'X-Recharge-Topic': 'charge/paid',
                'X-Recharge-Hmac-Sha256': crypto.createHash('sha256').update(SECRETS.recharge + body).digest('hex'),
            },
        });

        assert.equal(res.status, 200);
        assert.equal(lines(outDir)[0].topic, 'charge/paid');
    }));

test('oversized bodies get 413, unknown routes 404, wrong verbs 405', () =>
    withServer(async (base) => {
        const huge = await fetch(`${base}/webhooks/shopify`, { method: 'POST', body: 'x'.repeat(MAX_BODY_BYTES + 1) });
        const missing = await fetch(`${base}/webhooks/stripe`, { method: 'POST', body: '{}' });
        const wrongVerb = await fetch(`${base}/webhooks/shopify`);

        assert.equal(huge.status, 413);
        assert.equal(missing.status, 404);
        assert.equal(wrongVerb.status, 405);
    }));
