# Runbook: when the numbers don't match

This page is for the operations team, not developers. It explains what each StorePulse
warning means and what to do about it.

## The daily routine

1. The pipeline runs overnight: it syncs Shopify, Recharge and Klaviyo, updates the Google
   Sheet and runs the checks.
2. At 7am you get the **StorePulse daily digest** email. It's a short summary: sales, MRR,
   churn, and whether anything needs attention.
3. If the subject line starts with ⚠️, open the **Reconciliation** tab in the sheet (or the
   dashboard) and work through the high-priority items first.

A green digest ("No data issues need attention") means Shopify, Recharge and Klaviyo agree
and there is nothing to do.

---

## The checks, one by one

### 🔴 Recharge charge with no Shopify order: *high*

**What it means:** the customer was charged for their subscription, but no order was
created in Shopify. **Nothing will be shipped.**

**What to do:**
1. Open the charge in Recharge (search by the charge ID or the customer's email, both in
   the issue text).
2. If the charge shows an error pushing to Shopify, use Recharge's option to retry it.
3. If that doesn't work, create the order in Shopify manually and tag it `Subscription`.
4. If several appear on the same day, the Recharge ↔ Shopify connection may be broken:
   tell the tech team.

### 🔴 Recharge and Shopify disagree on the amount: *high*

**What it means:** a subscription charge and the Shopify order it created have different
totals, so subscription revenue won't match between the two systems.

**Usual causes:** shipping or tax is configured differently in Recharge and Shopify (a
difference like $4.99 is almost always shipping), a discount applied in one place only, or
someone edited the order afterwards.

**What to do:** look at one example. If every mismatch has the same difference, it's a
settings problem: fix the shipping or tax rule once and the new orders will match. If
they're all different, check whether the orders were edited by hand.

### 🟠 Subscription order Recharge doesn't know about: *medium*

**What it means:** Shopify has an order tagged as a subscription, but no Recharge charge
points to it.

**Usual causes:** someone added the `Subscription` tag to a normal order by hand, or a
charge record didn't sync.

**What to do:** if the order was a manual one-off, remove the `Subscription` tag. Otherwise,
look the customer up in Recharge to see what happened to that charge.

### 🟠 Order never reached Klaviyo: *medium*

**What it means:** Klaviyo has no record of the order. That customer didn't get the
post-purchase emails (thank-you, review request, replenishment reminder), and Klaviyo's
revenue numbers are low.

**Usual causes:** the order was created by another app or imported, or the Klaviyo ↔ Shopify
integration was briefly disconnected.

**What to do:** a handful spread over months is normal. More than a few in one day means
the integration needs checking: in Klaviyo, go to *Integrations → Shopify* and make sure it
says connected.

### 🔵 Klaviyo order value differs from Shopify: *low*

**What it means:** Klaviyo recorded a different amount than the Shopify total, usually the
amount *before* tax and shipping.

**What to do:** nothing urgent. Emails still work. Just **don't use Klaviyo's revenue
figures for finance reporting**. Use StorePulse or Shopify.

### 🔵 Order tracked more than once in Klaviyo: *low*

**What it means:** the same order was sent to Klaviyo twice. Klaviyo double counts the
revenue, and the customer may get duplicate emails.

**Usual cause:** two things both sending "Placed Order", e.g. the official Shopify
integration *and* an older custom script or app.

**What to do:** if it keeps happening, ask the tech team to find and switch off the second
source.

### ⚪ Test orders in the data: *info*

Test orders are excluded from all StorePulse reports. Shown so you know why StorePulse's
totals may be slightly lower than a dashboard that includes them.

---

## "StorePulse says one number, Shopify says another"

Some differences are expected, because the tools define things differently:

| If you see… | It's usually because… |
| --- | --- |
| A different daily total | StorePulse counts days in the store's time zone. An order at 11pm counts on that day, even though it's already the next day in UTC. |
| StorePulse is a bit lower | Test orders and cancelled orders are excluded. Refunds are deducted from net sales. |
| Revenue differs from "Total sales" | StorePulse's **net sales** exclude tax and shipping. Shopify's "Total sales" include them. See [metrics.md](metrics.md). |
| Last night's numbers are missing | The sync runs once a night. Anything after that appears in tomorrow's run. |

---

## When the sync itself fails

Every error message says which system failed and why:

| Message contains | Meaning | Fix |
| --- | --- | --- |
| `rejected the credentials` / HTTP 401 | The API token is wrong or was revoked | Create a new token and update it in the settings |
| `lacks permission` / HTTP 403 | The token is missing a permission | Add the missing scope to the app (see `.env.example`) |
| `waited out … rate limit` | Normal: the API asked us to slow down and we did | Nothing |
| `network error` | The internet or the platform was down | Run it again later |

**Running the sync again is always safe.** It only fetches what changed and never creates
duplicates. To rebuild everything from scratch: `storepulse sync --full`.
