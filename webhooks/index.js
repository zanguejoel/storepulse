'use strict';

const { createServer } = require('./src/server');

const secrets = {
    shopify: process.env.SHOPIFY_WEBHOOK_SECRET,
    recharge: process.env.RECHARGE_CLIENT_SECRET,
};

if (!secrets.shopify && !secrets.recharge) {
    console.error('Set SHOPIFY_WEBHOOK_SECRET and/or RECHARGE_CLIENT_SECRET before starting the webhook receiver.');
    process.exit(1);
}

const port = Number(process.env.PORT || 3000);
const outDir = process.env.WEBHOOK_OUT_DIR || 'webhook-events';

createServer({ secrets, outDir }).listen(port, () => {
    console.log(`Webhook receiver listening on :${port}, writing events to ${outDir}/`);
});
