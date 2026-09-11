'use strict';

const crypto = require('node:crypto');

/**
 * Shopify signs the raw request body: base64(HMAC-SHA256(appSecret, body)),
 * sent in the X-Shopify-Hmac-Sha256 header.
 */
function verifyShopify(rawBody, signature, secret) {
    if (!signature || !secret) return false;
    const expected = crypto.createHmac('sha256', secret).update(rawBody).digest('base64');
    return safeEqual(expected, signature);
}

/**
 * Recharge uses a plain hash rather than an HMAC: hex(SHA256(clientSecret + body)),
 * sent in the X-Recharge-Hmac-Sha256 header.
 */
function verifyRecharge(rawBody, signature, secret) {
    if (!signature || !secret) return false;
    const expected = crypto.createHash('sha256').update(secret).update(rawBody).digest('hex');
    return safeEqual(expected, signature.toLowerCase());
}

/** Constant-time comparison, so response timing can't leak how much of a signature matched. */
function safeEqual(a, b) {
    const left = Buffer.from(String(a));
    const right = Buffer.from(String(b));
    return left.length === right.length && crypto.timingSafeEqual(left, right);
}

module.exports = { verifyShopify, verifyRecharge, safeEqual };
