'use strict';

const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const test = require('node:test');
const { verifyShopify, verifyRecharge, safeEqual } = require('../src/verify');

const body = Buffer.from('{"id":6100000000123,"total_price":"55.92"}');

test('accepts a correct Shopify signature and rejects tampering', () => {
    const signature = crypto.createHmac('sha256', 'shpss_secret').update(body).digest('base64');

    assert.equal(verifyShopify(body, signature, 'shpss_secret'), true);
    assert.equal(verifyShopify(Buffer.from(body.toString().replace('55.92', '5.92')), signature, 'shpss_secret'), false);
    assert.equal(verifyShopify(body, signature, 'wrong-secret'), false);
    assert.equal(verifyShopify(body, undefined, 'shpss_secret'), false);
});

test('Recharge signatures are sha256(secret + body) in hex, case-insensitive', () => {
    const signature = crypto.createHash('sha256').update('rc_secret' + body.toString()).digest('hex');

    assert.equal(verifyRecharge(body, signature, 'rc_secret'), true);
    assert.equal(verifyRecharge(body, signature.toUpperCase(), 'rc_secret'), true);
    assert.equal(verifyRecharge(body, signature, 'other'), false);
});

test('safeEqual handles different lengths without throwing', () => {
    assert.equal(safeEqual('abc', 'abcd'), false);
    assert.equal(safeEqual('abc', 'abc'), true);
});
