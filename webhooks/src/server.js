'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { verifyShopify, verifyRecharge } = require('./verify');

const MAX_BODY_BYTES = 1024 * 1024;

const PROVIDERS = {
    '/webhooks/shopify': {
        name: 'shopify',
        verify: (body, headers, secrets) => verifyShopify(body, headers['x-shopify-hmac-sha256'], secrets.shopify),
        topic: (headers) => headers['x-shopify-topic'],
        // Shopify retries a delivery with the same X-Shopify-Webhook-Id.
        deliveryId: (headers) => headers['x-shopify-webhook-id'],
    },
    '/webhooks/recharge': {
        name: 'recharge',
        verify: (body, headers, secrets) => verifyRecharge(body, headers['x-recharge-hmac-sha256'], secrets.recharge),
        topic: (headers) => headers['x-recharge-topic'],
        deliveryId: () => undefined, // no delivery id header: fall back to a hash of the body
    },
};

/**
 * Receives Shopify and Recharge webhooks, verifies their signatures, drops duplicate
 * deliveries and appends each event as one JSON line to <outDir>/<YYYY-MM-DD>.jsonl.
 *
 * Deliberately small: no framework and no database. It answers quickly (Shopify
 * gives up after 5 seconds) and leaves processing to whatever reads the files.
 */
function createServer({ secrets, outDir, now = () => new Date(), rememberLast = 10_000 }) {
    const seen = new Map(); // insertion-ordered, so the oldest key is evicted first

    const remember = (key) => {
        seen.set(key, true);
        if (seen.size > rememberLast) seen.delete(seen.keys().next().value);
    };

    return http.createServer(async (req, res) => {
        try {
            const route = req.url.split('?')[0];

            if (req.method === 'GET' && route === '/healthz') return send(res, 200, { ok: true });

            const provider = PROVIDERS[route];
            if (!provider) return send(res, 404, { error: 'not found' });
            if (req.method !== 'POST') return send(res, 405, { error: 'method not allowed' });

            const body = await readBody(req, MAX_BODY_BYTES);
            if (body === null) return send(res, 413, { error: 'payload too large' });

            // Verify against the raw bytes: re-serialised JSON would never match the signature.
            if (!provider.verify(body, req.headers, secrets)) return send(res, 401, { error: 'invalid signature' });

            let payload;
            try {
                payload = JSON.parse(body.toString('utf8'));
            } catch {
                return send(res, 400, { error: 'invalid JSON' });
            }

            const id = provider.deliveryId(req.headers) || crypto.createHash('sha256').update(body).digest('hex');
            const key = `${provider.name}:${id}`;
            if (seen.has(key)) return send(res, 200, { ok: true, duplicate: true });
            remember(key);

            const receivedAt = now().toISOString();
            const event = { received_at: receivedAt, source: provider.name, topic: provider.topic(req.headers) ?? null, delivery_id: id, payload };
            await fs.promises.mkdir(outDir, { recursive: true });
            await fs.promises.appendFile(path.join(outDir, `${receivedAt.slice(0, 10)}.jsonl`), JSON.stringify(event) + '\n');

            return send(res, 200, { ok: true });
        } catch (error) {
            console.error('webhook handler failed:', error);
            return send(res, 500, { error: 'internal error' });
        }
    });
}

/** Resolves to the body Buffer, or null if it exceeds `limit` (the rest is drained, not buffered). */
function readBody(req, limit) {
    return new Promise((resolve, reject) => {
        const chunks = [];
        let size = 0;
        let tooLarge = false;
        req.on('data', (chunk) => {
            size += chunk.length;
            if (size > limit) tooLarge = true;
            if (!tooLarge) chunks.push(chunk);
        });
        req.on('end', () => resolve(tooLarge ? null : Buffer.concat(chunks)));
        req.on('error', reject);
    });
}

function send(res, status, body) {
    res.writeHead(status, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(body));
}

module.exports = { createServer, MAX_BODY_BYTES };
