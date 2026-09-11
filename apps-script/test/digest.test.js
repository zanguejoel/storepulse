'use strict';

// Runs the Apps Script file in a Node VM with fake SpreadsheetApp/MailApp/PropertiesService,
// so the digest logic is tested without deploying to Google.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const SOURCE = fs.readFileSync(path.join(__dirname, '..', 'Code.js'), 'utf8');

function load(globals = {}) {
    const context = vm.createContext({ ...globals });
    vm.runInContext(SOURCE, context);
    return context;
}

const SUMMARY = [
    { metric: 'as_of', label: 'As of', value: '2026-09-10', previous: '', change_pct: '', format: 'text' },
    { metric: 'net_sales_30d', label: 'Net sales (30 days)', value: 48210.5, previous: 46000, change_pct: 4.8, format: 'money' },
    { metric: 'mrr', label: 'MRR', value: 9120, previous: 9300, change_pct: -1.9, format: 'money' },
    { metric: 'churn_rate', label: 'Churn last month', value: 5.2, previous: '', change_pct: '', format: 'percent' },
];

const sheet = (rows) => ({ getDataRange: () => ({ getValues: () => rows }) });

test('a clean day produces a calm subject and a green light', () => {
    const { buildDigest } = load();
    const digest = buildDigest(SUMMARY, [], 'https://docs.google.com/spreadsheets/d/abc');

    assert.equal(digest.subject, 'StorePulse daily digest · 2026-09-10');
    assert.match(digest.body, /Net sales \(30 days\): \$48,210\.50 \(▲ 4\.8% vs previous period\)/);
    assert.match(digest.body, /MRR: \$9,120\.00 \(▼ 1\.9% vs previous period\)/);
    assert.match(digest.body, /Churn last month: 5\.2%$/m);
    assert.match(digest.body, /No data issues need attention/);
});

test('high-priority issues are surfaced in the subject and listed (max five)', () => {
    const { buildDigest } = load();
    const issues = Array.from({ length: 7 }, (_, i) => ({ check: 'charge_without_order', severity: 'high', summary: `Charge ${i} has no Shopify order` }));
    issues.push({ check: 'order_missing_in_klaviyo', severity: 'medium', summary: 'x' });

    const digest = buildDigest(SUMMARY, issues, '');

    assert.equal(digest.subject, '⚠️ StorePulse: 7 high-priority data issues');
    assert.match(digest.body, /7 high priority, 1 medium/);
    assert.equal((digest.body.match(/⚠️ Charge/g) || []).length, 5);
    assert.match(digest.body, /…and 2 more/);
});

test('sendDailyDigest reads both tabs and emails the configured recipients', () => {
    const sent = [];
    const tabs = {
        Summary: sheet([['metric', 'label', 'value', 'previous', 'change_pct', 'format'], ...SUMMARY.map(Object.values), ['', '', '', '', '', '']]),
        Reconciliation: sheet([['check', 'severity', 'reference', 'summary'], ['charge_amount_mismatch', 'high', '91000123', 'Charge 91000123 is $4.99 more than its order']]),
    };
    const ctx = load({
        SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: (n) => tabs[n], getUrl: () => 'https://sheet' }) },
        PropertiesService: { getScriptProperties: () => ({ getProperty: () => 'ops@example.com' }) },
        MailApp: { sendEmail: (msg) => sent.push(msg) },
    });

    ctx.sendDailyDigest();

    assert.equal(sent.length, 1);
    assert.equal(sent[0].to, 'ops@example.com');
    assert.equal(sent[0].subject, '⚠️ StorePulse: 1 high-priority data issue');
    assert.match(sent[0].body, /Charge 91000123 is \$4\.99 more than its order/);
});

test('refuses to run without recipients configured', () => {
    const ctx = load({
        SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => null, getUrl: () => '' }) },
        PropertiesService: { getScriptProperties: () => ({ getProperty: () => null }) },
        MailApp: { sendEmail: () => assert.fail('should not send') },
    });

    assert.throws(() => ctx.sendDailyDigest(), /DIGEST_RECIPIENTS/);
});

test('PCT_CHANGE custom formula', () => {
    const { PCT_CHANGE } = load();

    assert.equal(PCT_CHANGE(110, 100), 0.1);
    assert.equal(PCT_CHANGE(5, 0), '');
    assert.equal(PCT_CHANGE('n/a', 100), '');
});
