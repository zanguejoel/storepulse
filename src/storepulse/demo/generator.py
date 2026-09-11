"""
Deterministic fake data for a subscription supplement store, in the exact JSON shapes
Shopify, Recharge and Klaviyo return, with a known number of cross-system problems
planted in it.

Because the data is raw API JSON (GraphQL nodes, Recharge objects, Klaviyo JSON:API
events), the demo exercises the real clients' parsing and pagination, not a shortcut.
"""

from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
TAX_RATE = Decimal("0.13")  # Ontario HST
SHIPPING = Decimal("9.99")
FREE_SHIPPING_OVER = Decimal("75.00")
SUBSCRIBER_PRICE = Decimal("0.90")  # subscribe & save 10%
GRACE = timedelta(days=1)  # planted issues are always older than the reconciliation grace period


@dataclass(frozen=True)
class Product:
    sku: str
    title: str
    price: Decimal
    subscribable: bool


PRODUCTS = (
    Product("WHEY-CHOC-2LB", "Whey Isolate, Chocolate (2 lb)", Decimal("54.99"), True),
    Product("WHEY-VAN-2LB", "Whey Isolate, Vanilla (2 lb)", Decimal("54.99"), True),
    Product("PRE-BERRY", "Pre-Workout, Berry Blast", Decimal("39.99"), True),
    Product("CREATINE-300", "Creatine Monohydrate (300 g)", Decimal("29.99"), True),
    Product("HYDRATE-30", "Electrolyte Hydration Mix (30 pack)", Decimal("24.99"), True),
    Product("BANDS-5", "Resistance Band Set", Decimal("34.99"), False),
    Product("SHAKER-28", "Shaker Bottle (28 oz)", Decimal("14.99"), False),
    Product("STRAPS", "Lifting Straps", Decimal("19.99"), False),
)

FIRST = [
    "Ava", "Liam", "Noah", "Emma", "Mia", "Lucas", "Zoe", "Ethan", "Aria", "Mason",
    "Leah", "Owen", "Chloe", "Jack", "Nora", "Eli", "Maya", "Leo", "Ruby", "Kai",
]  # fmt: skip
LAST = [
    "Tremblay", "Nguyen", "Singh", "Martin", "Roy", "Wilson", "Patel", "Chen", "Gagnon",
    "Brown", "Lee", "Taylor", "Côté", "Khan", "Smith", "Fortin", "Ali", "Clark",
]  # fmt: skip
CANCEL_REASONS = ["Too expensive", "Have too much product", "Switching flavour", "Moving", "Other"]

EXPECTED_ISSUES = {
    "charge_without_order": 3,
    "charge_amount_mismatch": 4,
    "subscription_order_without_charge": 2,
    "order_missing_in_klaviyo": 12,
    "klaviyo_value_mismatch": 2,
    "duplicate_klaviyo_event": 3,
    "test_orders_present": 5,
}


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _money_set(amount: Decimal) -> dict:
    return {"shopMoney": {"amount": str(amount), "currencyCode": "CAD"}}


def _add_interval(moment: datetime, unit: str, frequency: int) -> datetime:
    if unit == "week":
        return moment + timedelta(weeks=frequency)
    month = moment.month - 1 + frequency
    year, month = moment.year + month // 12, month % 12 + 1
    return moment.replace(year=year, month=month, day=min(moment.day, 28))


@dataclass
class _Customer:
    shopify_id: int
    recharge_id: int
    profile_id: str
    email: str


@dataclass
class _Order:
    id: int
    number: int
    customer: _Customer
    created: datetime
    lines: list[tuple[Product, int, Decimal]]  # product, qty, unit price
    subscription: bool
    discount_rate: Decimal = Decimal("0")
    test: bool = False
    cancelled: datetime | None = None
    refunded: Decimal = Decimal("0.00")
    updated: datetime | None = None

    @property
    def gross(self) -> Decimal:
        return sum((price * qty for _, qty, price in self.lines), Decimal("0"))

    @property
    def discount(self) -> Decimal:
        return _cents(self.gross * self.discount_rate)

    @property
    def subtotal(self) -> Decimal:
        return _cents(self.gross - self.discount)

    @property
    def shipping(self) -> Decimal:
        return Decimal("0.00") if self.subscription or self.subtotal >= FREE_SHIPPING_OVER else SHIPPING

    @property
    def tax(self) -> Decimal:
        return _cents((self.subtotal + self.shipping) * TAX_RATE)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.shipping + self.tax

    def node(self) -> dict:
        status = "PAID"
        if self.refunded:
            status = "REFUNDED" if self.refunded >= self.total else "PARTIALLY_REFUNDED"
        if self.cancelled and not self.refunded:
            status = "VOIDED"
        tags = ["Subscription", "Subscription Recurring Order"] if self.subscription else []
        return {
            "id": f"gid://shopify/Order/{self.id}",
            "name": f"#{self.number}",
            "createdAt": _iso(self.created),
            "processedAt": _iso(self.created),
            "updatedAt": _iso(self.updated or self.created),
            "cancelledAt": _iso(self.cancelled) if self.cancelled else None,
            "test": self.test,
            "email": self.customer.email,
            "displayFinancialStatus": status,
            "currencyCode": "CAD",
            "tags": tags,
            "sourceName": "subscription_contract" if self.subscription else "web",
            "customer": {"id": f"gid://shopify/Customer/{self.customer.shopify_id}"},
            "subtotalPriceSet": _money_set(self.subtotal),
            "totalDiscountsSet": _money_set(self.discount),
            "totalTaxSet": _money_set(self.tax),
            "totalShippingPriceSet": _money_set(self.shipping),
            "totalPriceSet": _money_set(self.total),
            "totalRefundedSet": _money_set(self.refunded),
            "lineItems": {
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {
                        "id": f"gid://shopify/LineItem/{self.id * 10 + i}",
                        "sku": product.sku,
                        "title": product.title,
                        "quantity": qty,
                        "originalUnitPriceSet": _money_set(price),
                        "totalDiscountSet": _money_set(_cents(price * qty * self.discount_rate)),
                    }
                    for i, (product, qty, price) in enumerate(self.lines)
                ],
            },
        }


@dataclass
class _Charge:
    id: int
    customer: _Customer
    processed: datetime
    status: str
    total: Decimal
    order: _Order | None

    def json(self) -> dict:
        return {
            "id": self.id,
            "customer": {
                "id": self.customer.recharge_id,
                "email": self.customer.email,
                "external_customer_id": {"ecommerce": str(self.customer.shopify_id)},
            },
            "status": self.status,
            "total_price": str(self.total),
            "processed_at": _iso(self.processed),
            "scheduled_at": _iso(self.processed.replace(hour=0, minute=0)),
            "external_order_id": {"ecommerce": str(self.order.id) if self.order else None},
            "updated_at": _iso(self.processed + timedelta(minutes=2)),
        }


@dataclass
class DemoData:
    as_of: datetime
    shopify_orders: list[dict]
    recharge_subscriptions: list[dict]
    recharge_charges: list[dict]
    klaviyo_events: list[dict]
    klaviyo_profiles: list[dict]
    expected_issues: dict[str, int] = field(default_factory=lambda: dict(EXPECTED_ISSUES))


def generate(as_of: datetime | None = None, seed: int = 7) -> DemoData:
    rng = random.Random(seed)
    as_of = (as_of or datetime.now(UTC)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    start = as_of - timedelta(days=365)

    customers = [
        _Customer(
            shopify_id=7200000000000 + i,
            recharge_id=31000000 + i,
            profile_id=f"01PROFILE{i:06d}",
            email=f"{rng.choice(FIRST).lower()}.{rng.choice(LAST).lower().replace('ô', 'o')}{i}@example.com",
        )
        for i in range(600)
    ]
    order_ids = itertools.count(6100000000001)
    order_numbers = itertools.count(1001)
    charge_ids = itertools.count(91000001)
    orders: list[_Order] = []
    charges: list[_Charge] = []
    subscriptions: list[dict] = []

    def new_order(customer: _Customer, created: datetime, lines, subscription: bool) -> _Order:
        order = _Order(next(order_ids), 0, customer, created, lines, subscription)
        orders.append(order)
        return order

    # --- Subscriptions and the charges/orders they generate --------------------------
    subscribable = [p for p in PRODUCTS if p.subscribable]
    for i in range(300):
        customer = customers[i]
        created = start + timedelta(days=365 * rng.random() ** 0.7, hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
        if created > as_of - timedelta(hours=1):
            created = as_of - timedelta(hours=rng.randint(2, 48))
        product = rng.choice(subscribable)
        quantity = 2 if rng.random() < 0.15 else 1
        unit, frequency = rng.choices([("month", 1), ("month", 2), ("week", 4)], weights=[70, 18, 12])[0]
        price = _cents(product.price * SUBSCRIBER_PRICE)

        ended: datetime | None = None
        moment = created
        first = True
        while moment <= as_of:
            if not first and rng.random() < 0.06:  # churn happens between charges
                ended = moment - timedelta(days=rng.randint(1, 10))
                break
            status = "error" if not first and rng.random() < 0.03 else "success"
            order = None
            if status == "success":
                order = new_order(customer, moment, [(product, quantity, price)], subscription=True)
            charges.append(_Charge(next(charge_ids), customer, moment, status, order.total if order else price, order))
            first = False
            renewal = _add_interval(moment, unit, frequency)
            moment = renewal.replace(hour=rng.randint(5, 7), minute=rng.randint(0, 59))  # Recharge runs early morning

        subscriptions.append(
            {
                "id": 48000000 + i,
                "customer_id": customer.recharge_id,
                "address_id": 52000000 + i,
                "status": "cancelled" if ended else "active",
                "product_title": product.title,
                "sku": product.sku,
                "price": str(price),
                "quantity": quantity,
                "order_interval_unit": unit,
                "order_interval_frequency": frequency,
                "charge_interval_frequency": frequency,
                "created_at": _iso(created),
                "updated_at": _iso(ended or created),
                "cancelled_at": _iso(ended) if ended else None,
                "cancellation_reason": rng.choice(CANCEL_REASONS) if ended else None,
                "next_charge_scheduled_at": None if ended else moment.date().isoformat(),
            }
        )

    # --- One-time orders -------------------------------------------------------------
    for _ in range(1500):
        # Evening shoppers in Toronto land just after midnight UTC: the classic "wrong day" trap.
        created = start + timedelta(
            days=int(365 * rng.random() ** 0.85), hours=rng.choice([0, 1, 2, 3, 14, 17, 19, 22, 23]), minutes=rng.randint(0, 59)
        )
        if created >= as_of:
            continue
        customer = rng.choice(customers[:350]) if rng.random() < 0.6 else rng.choice(customers[300:])
        lines = [(p, rng.choice([1, 1, 1, 2]), p.price) for p in rng.sample(PRODUCTS, rng.choice([1, 1, 2, 3]))]
        order = new_order(customer, created, lines, subscription=False)
        if rng.random() < 0.2:
            order.discount_rate = Decimal("0.15")
        roll = rng.random()
        if roll < 0.025:
            order.refunded = order.total
            order.updated = created + timedelta(days=rng.randint(2, 20))
        elif roll < 0.04:
            order.refunded = _cents(order.lines[0][2] * (1 + TAX_RATE))
            order.updated = created + timedelta(days=rng.randint(2, 20))
        elif roll < 0.05:
            order.cancelled = created + timedelta(hours=2)
            order.updated = order.cancelled
        order.updated = min(order.updated or created, as_of)

    # --- Test orders (should be ignored by every report) -------------------------------
    for _ in range(EXPECTED_ISSUES["test_orders_present"]):
        order = new_order(
            customers[-1],
            as_of - timedelta(days=rng.randint(2, 20), hours=3),
            [(PRODUCTS[6], 1, PRODUCTS[6].price)],
            subscription=False,
        )
        order.test = True

    orders.sort(key=lambda o: o.created)
    for order in orders:
        order.number = next(order_numbers)

    # --- Plant the Shopify <-> Recharge problems ---------------------------------------
    eligible = [c for c in charges if c.order and c.processed < as_of - GRACE]
    picks = rng.sample(eligible, 3 + 4 + 2)
    missing_order, wrong_amount, missing_charge = picks[:3], picks[3:7], picks[7:]

    removed_orders = {c.order.id for c in missing_order}  # the order never reached Shopify
    for charge in wrong_amount:  # e.g. shipping added in Recharge but not on the Shopify order
        charge.total += Decimal("4.99")
    charges = [c for c in charges if c not in missing_charge]  # a subscription order with no charge record
    orders = [o for o in orders if o.id not in removed_orders]

    # --- Klaviyo "Placed Order" events, with its own planted problems -------------------
    trackable = [o for o in orders if not o.test]
    eligible_k = [o for o in trackable if not o.cancelled and o.created < as_of - GRACE]
    k_picks = rng.sample(eligible_k, 12 + 2 + 3)
    untracked = {o.id for o in k_picks[:12]}
    subtotal_only = {o.id for o in k_picks[12:14]}  # value sent without tax/shipping
    doubled = {o.id for o in k_picks[14:]}  # tracked twice by two integrations

    events = []
    event_ids = itertools.count(1)
    for order in trackable:
        if order.id in untracked:
            continue
        value = order.subtotal if order.id in subtotal_only else order.total
        copies = 2 if order.id in doubled else 1
        for copy in range(copies):
            moment = order.created + timedelta(seconds=30 + 90 * copy)
            events.append(
                {
                    "type": "event",
                    "id": f"EV{next(event_ids):09d}",
                    "attributes": {
                        "timestamp": int(moment.timestamp()),
                        "datetime": _iso(moment),
                        "event_properties": {
                            "$event_id": str(order.id),
                            "$value": float(value),
                            "ItemNames": [p.title for p, _, _ in order.lines],
                        },
                    },
                    "relationships": {
                        "profile": {"data": {"type": "profile", "id": order.customer.profile_id}},
                        "metric": {"data": {"type": "metric", "id": "PLACEDORDER"}},
                    },
                }
            )

    profiles = [{"type": "profile", "id": c.profile_id, "attributes": {"email": c.email}} for c in customers]

    return DemoData(
        as_of=as_of,
        shopify_orders=[o.node() for o in orders],
        recharge_subscriptions=subscriptions,
        recharge_charges=[c.json() for c in charges],
        klaviyo_events=events,
        klaviyo_profiles=profiles,
    )
