"""
Generate synthetic source data for "Southbank Homewares" (a fictional Melbourne
e-commerce brand) for 1 Jan - 30 Jun 2026.

Two outputs:
  data/raw/*.csv                         -> system exports, WITH realistic data problems
  data/client_records/xero_profit_and_loss.csv -> the client's "official" books,
                                            computed independently from clean events

The P&L is calculated here in pandas-free Python from the clean events, NOT from
the SQL models. That makes the reconciliation tests in dbt a genuine, independent check.

Planted data problems (see docs/INVESTIGATIONS.md):
  A  Shopify connector re-sync duplicated ~1.2% of order lines
  B  Shopify & Amazon prices include 10% GST; the books are ex-GST
  C  Shopify timestamps are UTC; the books use Melbourne dates (AEDT/AEST)
  D  Refunds are booked in the month the refund was processed, not the order month
  E  Stripe amounts are in cents
  F  Amazon settlement dates are DD.MM.YYYY and fees are negative numbers
  G  Employee E007 transferred Melbourne -> Brisbane on 1 Apr; the employee
     master only shows her CURRENT location
  H  Weekend shifts attract penalty rates (Sat 1.25x, Sun 1.5x)
  I  Deputy contains REJECTED duplicate timesheets and PENDING (unpaid) ones
  J  The client's bookkeeper miscoded $1,850.00 of March Amazon fees to
     Merchant Fees / Melbourne (a genuine error in the client's records)

Run:  python scripts/generate_data.py
"""
from __future__ import annotations

import csv
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SEED = 20260101
MEL = ZoneInfo("Australia/Melbourne")
UTC = ZoneInfo("UTC")
START, END = date(2026, 1, 1), date(2026, 6, 30)
GST = 1.10
SUPER_RATE = 0.12
STRIPE_PCT, STRIPE_FIXED_CENTS = 0.0175, 30
AMAZON_COMMISSION = 0.15
AMAZON_FBA_FEE = 5.40
AMAZON_COMMISSION_REFUND_SHARE = 0.80  # Amazon keeps 20% as a refund admin fee
PENALTY = {5: 1.25, 6: 1.50}  # weekday() 5 = Saturday, 6 = Sunday
MISCODED_AMOUNT = 1850.00

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
CLIENT = ROOT / "data" / "client_records"

STATE_TO_LOCATION = {
    "VIC": "Melbourne", "SA": "Melbourne", "TAS": "Melbourne", "WA": "Melbourne", "NT": "Melbourne",
    "NSW": "Brisbane", "QLD": "Brisbane", "ACT": "Brisbane",
}
STATE_WEIGHTS = {"NSW": 30, "VIC": 27, "QLD": 20, "WA": 10, "SA": 7, "ACT": 3, "TAS": 2, "NT": 1}

# sku, name, category, retail price incl GST, unit cost ex GST
PRODUCTS = [
    ("KIT-001", "Stoneware Dinner Plate Set (4)", "Kitchen", 59.95, 21.40),
    ("KIT-002", "Linen Tea Towel Pack (3)", "Kitchen", 29.95, 8.90),
    ("KIT-003", "Acacia Serving Board", "Kitchen", 44.95, 15.20),
    ("KIT-004", "Glass Storage Jar 1L", "Kitchen", 19.95, 5.60),
    ("KIT-005", "Cast Iron Skillet 26cm", "Kitchen", 89.95, 34.80),
    ("KIT-006", "Ceramic Mug Set (4)", "Kitchen", 39.95, 12.10),
    ("KIT-007", "Copper Measuring Cups", "Kitchen", 34.95, 11.30),
    ("KIT-008", "Bamboo Utensil Set", "Kitchen", 24.95, 6.70),
    ("BAT-001", "Waffle Bath Towel", "Bath", 49.95, 16.80),
    ("BAT-002", "Turkish Hand Towel Pair", "Bath", 34.95, 11.20),
    ("BAT-003", "Terrazzo Soap Dish", "Bath", 22.95, 6.40),
    ("BAT-004", "Linen Shower Curtain", "Bath", 79.95, 27.50),
    ("BAT-005", "Bath Mat - Cotton Tufted", "Bath", 44.95, 14.90),
    ("BAT-006", "Amber Glass Dispenser Set", "Bath", 39.95, 12.80),
    ("LIV-001", "Wool Throw Rug", "Living", 129.95, 52.00),
    ("LIV-002", "Linen Cushion Cover 50cm", "Living", 39.95, 11.90),
    ("LIV-003", "Rattan Storage Basket", "Living", 64.95, 23.10),
    ("LIV-004", "Soy Candle - Eucalyptus", "Living", 34.95, 9.80),
    ("LIV-005", "Ceramic Vase - Large", "Living", 74.95, 26.40),
    ("LIV-006", "Jute Floor Rug 160x230", "Living", 149.95, 61.50),
    ("LIV-007", "Oak Picture Frame A3", "Living", 49.95, 15.60),
    ("LIV-008", "Linen Table Runner", "Living", 44.95, 13.70),
    ("LIV-009", "Reed Diffuser - Native Fig", "Living", 39.95, 10.40),
    ("LIV-010", "Stoneware Planter 20cm", "Living", 54.95, 19.30),
]
PRICE = {p[0]: p[3] for p in PRODUCTS}
COST = {p[0]: p[4] for p in PRODUCTS}

# Fictional staff. E007 works in Melbourne until 31 Mar, then Brisbane.
EMPLOYEES = [
    ("E001", "Alex Nguyen", "Melbourne", 32.50),
    ("E002", "Priya Sharma", "Melbourne", 31.20),
    ("E003", "Tom Walsh", "Melbourne", 34.00),
    ("E004", "Mei Lin", "Melbourne", 30.80),
    ("E005", "Jack O'Brien", "Melbourne", 31.90),
    ("E006", "Sofia Rossi", "Melbourne", 33.40),
    ("E007", "Hannah Tran", "Brisbane", 32.10),  # CURRENT location only (planted G)
    ("E008", "Liam Patel", "Brisbane", 31.50),
    ("E009", "Grace Kim", "Brisbane", 35.60),
    ("E010", "Noah Fraser", "Brisbane", 30.90),
]
RATE = {e[0]: e[3] for e in EMPLOYEES}
TRANSFER_DATE = date(2026, 4, 1)


def location_on(emp_id: str, d: date) -> str:
    if emp_id == "E007":
        return "Melbourne" if d < TRANSFER_DATE else "Brisbane"
    return next(e[2] for e in EMPLOYEES if e[0] == emp_id)


def days(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def month(d: date) -> str:
    return d.strftime("%Y-%m")


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    rng = random.Random(SEED)
    # P&L accumulator: (month, location, account_code) -> amount
    pnl: dict[tuple[str, str, str], float] = defaultdict(float)

    # ------------------------------------------------------------------ products
    write_csv(RAW / "products.csv",
              ["sku", "product_name", "category", "retail_price_inc_gst", "unit_cost_ex_gst"],
              [list(p) for p in PRODUCTS])

    # ------------------------------------------------------------------ Shopify
    hour_weights = [1, 1, 0, 0, 0, 0, 1, 2, 3, 4, 5, 5, 6, 6, 5, 5, 5, 6, 7, 8, 9, 9, 8, 5]
    states, sweights = zip(*STATE_WEIGHTS.items())
    skus = [p[0] for p in PRODUCTS]
    shop_lines, shop_refunds, stripe = [], [], []
    order_no, refund_no, txn_no = 10001, 1, 1

    for i, d in enumerate(days(START, END)):
        growth = 1 + 0.035 * (d.month - 1)
        weekend = 1.25 if d.weekday() >= 5 else 1.0
        n_orders = max(5, int(rng.gauss(26 * growth * weekend, 4)))
        for _ in range(n_orders):
            hour = rng.choices(range(24), weights=hour_weights)[0]
            local = datetime.combine(d, time(hour, rng.randint(0, 59), rng.randint(0, 59)), tzinfo=MEL)
            created_utc = local.astimezone(UTC)
            state = rng.choices(states, weights=sweights)[0]
            location = STATE_TO_LOCATION[state]
            order_id = f"SH{order_no}"
            order_no += 1
            has_code = rng.random() < 0.15
            order_total = 0.0
            for k, sku in enumerate(rng.sample(skus, rng.choices([1, 2, 3], [60, 30, 10])[0]), start=1):
                qty = rng.choices([1, 2], [85, 15])[0]
                gross = round(PRICE[sku] * qty, 2)
                discount = round(gross * 0.10, 2) if has_code else 0.0
                net_inc = round(gross - discount, 2)
                order_total += net_inc
                line_id = f"{order_id}-{k}"
                shop_lines.append([order_id, line_id, created_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), state,
                                   sku, qty, f"{PRICE[sku]:.2f}", f"{discount:.2f}", "AUD"])
                # Books: sales ex GST + COGS, by Melbourne order date
                pnl[(month(d), location, "200")] += net_inc / GST
                pnl[(month(d), location, "310")] += COST[sku] * qty

                if rng.random() < 0.04:  # full line refund
                    r_local = local + timedelta(days=rng.randint(3, 20), hours=rng.randint(0, 8))
                    if r_local.date() <= END:
                        r_id = f"RF{refund_no:05d}"
                        refund_no += 1
                        shop_refunds.append([r_id, order_id, line_id,
                                             r_local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                             qty, f"{net_inc:.2f}"])
                        pnl[(month(r_local.date()), location, "200")] -= net_inc / GST
                        stripe.append([f"txn_{txn_no:06d}", "refund", order_id, -round(net_inc * 100), 0,
                                       -round(net_inc * 100), int(r_local.timestamp()), "aud"])
                        txn_no += 1

            amount_c = round(order_total * 100)
            fee_c = round(amount_c * STRIPE_PCT + STRIPE_FIXED_CENTS)
            stripe.append([f"txn_{txn_no:06d}", "charge", order_id, amount_c, fee_c, amount_c - fee_c,
                           int(local.timestamp()), "aud"])
            txn_no += 1
            pnl[(month(d), location, "404")] += fee_c / 100

    # Planted A: connector re-sync duplicated some lines (appended at the end of the export)
    dupes = rng.sample(shop_lines, int(len(shop_lines) * 0.012))
    shop_lines_export = shop_lines + [list(r) for r in dupes]

    # Stripe payouts: everything becomes available 2 days after the transaction (Melbourne date)
    by_payout_day: dict[date, int] = defaultdict(int)
    for t in stripe:
        avail = datetime.fromtimestamp(t[6], MEL).date() + timedelta(days=2)
        by_payout_day[avail] += t[5]
    for pd_, net in sorted(by_payout_day.items()):
        if pd_ <= END:
            ts = int(datetime.combine(pd_, time(9, 0), tzinfo=MEL).timestamp())
            stripe.append([f"po_{pd_:%Y%m%d}", "payout", "", -net, 0, -net, ts, "aud"])

    write_csv(RAW / "shopify_order_lines.csv",
              ["order_id", "line_id", "created_at", "shipping_province", "sku", "quantity",
               "unit_price", "line_discount", "currency"], shop_lines_export)
    write_csv(RAW / "shopify_refunds.csv",
              ["refund_id", "order_id", "line_id", "processed_at", "quantity", "amount"], shop_refunds)
    write_csv(RAW / "stripe_balance_transactions.csv",
              ["id", "type", "order_id", "amount", "fee", "net", "created", "currency"], stripe)

    # ------------------------------------------------------------------ Amazon (FBA)
    amz = []
    amz_no = 0
    amz_fees_by_month: dict[str, float] = defaultdict(float)

    def settlement_id(d: date) -> str:
        return f"SET-{(d - date(2025, 12, 29)).days // 14 + 1:03d}"

    for d in days(START, END):
        for _ in range(rng.randint(6, 12)):
            amz_no += 1
            order_id = f"250-{3000000 + amz_no:07d}-{rng.randint(1000000, 9999999)}"
            sku = rng.choice(skus)
            qty = rng.choices([1, 2], [90, 10])[0]
            posted = d + timedelta(days=rng.choices([0, 1, 2], [50, 35, 15])[0])
            if posted > END:
                continue
            principal = round(PRICE[sku] * 1.05 * qty, 2)  # Amazon price is 5% higher
            commission = round(principal * AMAZON_COMMISSION, 2)
            fba = round(AMAZON_FBA_FEE * qty, 2)
            sid, ds = settlement_id(posted), posted.strftime("%d.%m.%Y")
            amz += [
                [sid, ds, order_id, sku, qty, "Order", "ItemPrice", "Principal", f"{principal:.2f}"],
                [sid, ds, order_id, sku, qty, "Order", "ItemFees", "Commission", f"{-commission:.2f}"],
                [sid, ds, order_id, sku, qty, "Order", "ItemFees", "FBAPerUnitFulfillmentFee", f"{-fba:.2f}"],
            ]
            m = month(posted)
            pnl[(m, "Amazon FBA", "201")] += principal / GST
            pnl[(m, "Amazon FBA", "310")] += COST[sku] * qty
            amz_fees_by_month[m] += commission + fba

            if rng.random() < 0.03:
                r_posted = posted + timedelta(days=rng.randint(5, 25))
                if r_posted <= END:
                    back = round(commission * AMAZON_COMMISSION_REFUND_SHARE, 2)
                    rs, rds = settlement_id(r_posted), r_posted.strftime("%d.%m.%Y")
                    amz += [
                        [rs, rds, order_id, sku, qty, "Refund", "ItemPrice", "Principal", f"{-principal:.2f}"],
                        [rs, rds, order_id, sku, qty, "Refund", "ItemFees", "Commission", f"{back:.2f}"],
                    ]
                    rm = month(r_posted)
                    pnl[(rm, "Amazon FBA", "201")] -= principal / GST
                    amz_fees_by_month[rm] -= back

    for m, v in amz_fees_by_month.items():
        pnl[(m, "Amazon FBA", "405")] += v

    write_csv(RAW / "amazon_settlement.csv",
              ["settlement-id", "posted-date", "order-id", "sku", "quantity-purchased", "transaction-type",
               "amount-type", "amount-description", "amount"], amz)

    # ------------------------------------------------------------------ Deputy timesheets + payroll
    write_csv(RAW / "employees.csv", ["employee_id", "full_name", "home_location", "hourly_rate"],
              [list(e) for e in EMPLOYEES])

    staffing = {"Melbourne": {0: 3, 1: 3, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1},
                "Brisbane": {0: 2, 1: 2, 2: 2, 3: 2, 4: 2, 5: 1, 6: 0}}
    timesheets, paid_shifts = [], []
    ts_no = 1
    for d in days(START, END):
        for loc, need in staffing.items():
            pool = [e[0] for e in EMPLOYEES if location_on(e[0], d) == loc]
            for emp in rng.sample(pool, min(need[d.weekday()], len(pool))):
                start_h = rng.choice([7, 8]) if d.weekday() < 5 else 8
                start = datetime.combine(d, time(start_h, 0))
                length = timedelta(hours=8.5 if d.weekday() < 5 else 6,
                                   minutes=rng.choice([-15, 0, 0, 0, 15, 30]))
                end = start + length
                brk = 30
                hours = (end - start).total_seconds() / 3600 - brk / 60
                status = "APPROVED"
                if d >= date(2026, 6, 29) and rng.random() < 0.6:
                    status = "PENDING"  # not yet approved -> not paid, not accrued
                row = [f"TS{ts_no:06d}", emp, loc, d.isoformat(), start.strftime("%Y-%m-%d %H:%M"),
                       end.strftime("%Y-%m-%d %H:%M"), brk, status]
                ts_no += 1
                timesheets.append(row)
                if status == "APPROVED":
                    paid_shifts.append((emp, loc, d, hours))
                    if rng.random() < 0.025:  # Planted I: duplicate submission, rejected by manager
                        timesheets.append([f"TS{ts_no:06d}"] + row[1:7] + ["REJECTED"])
                        ts_no += 1

    rng.shuffle(timesheets)
    write_csv(RAW / "deputy_timesheets.csv",
              ["timesheet_id", "employee_id", "location", "shift_date", "start_time", "end_time",
               "break_minutes", "status"], timesheets)

    # Books: wages accrued by shift date and shift location (approved only), plus 12% super
    for emp, loc, d, hours in paid_shifts:
        cost = hours * RATE[emp] * PENALTY.get(d.weekday(), 1.0)
        pnl[(month(d), loc, "477")] += cost
        pnl[(month(d), loc, "478")] += cost * SUPER_RATE

    # Payroll: fortnightly pay runs, Mon-Sun, paid the following Wednesday
    payroll = []
    period_start = date(2025, 12, 29)
    while period_start + timedelta(days=13) <= END:
        period_end = period_start + timedelta(days=13)
        run_id = f"PR-{period_end:%Y%m%d}"
        agg: dict[tuple[str, str], float] = defaultdict(float)
        for emp, _loc, d, hours in paid_shifts:
            if period_start <= d <= period_end:
                etype = {5: "SATURDAY", 6: "SUNDAY"}.get(d.weekday(), "ORDINARY")
                agg[(emp, etype)] += hours
        for emp in sorted({k[0] for k in agg}):
            gross = 0.0
            for etype, mult in (("ORDINARY", 1.0), ("SATURDAY", 1.25), ("SUNDAY", 1.5)):
                h = agg.get((emp, etype), 0)
                if h:
                    amt = round(h * RATE[emp] * mult, 2)
                    gross += amt
                    payroll.append([run_id, period_start.isoformat(), period_end.isoformat(),
                                    (period_end + timedelta(days=3)).isoformat(), emp, etype,
                                    round(h, 2), f"{RATE[emp] * mult:.4f}", f"{amt:.2f}"])
            payroll.append([run_id, period_start.isoformat(), period_end.isoformat(),
                            (period_end + timedelta(days=3)).isoformat(), emp, "SUPER", "", "",
                            f"{round(gross * SUPER_RATE, 2):.2f}"])
        period_start += timedelta(days=14)

    write_csv(RAW / "payroll_lines.csv",
              ["pay_run_id", "period_start", "period_end", "pay_date", "employee_id", "earnings_type",
               "hours", "rate", "amount"], payroll)

    # ------------------------------------------------------------------ Xero P&L (client records)
    # Planted J: bookkeeper coded part of March's Amazon fee invoice to Merchant Fees / Melbourne
    pnl[("2026-03", "Amazon FBA", "405")] -= MISCODED_AMOUNT
    pnl[("2026-03", "Melbourne", "404")] += MISCODED_AMOUNT

    accounts = {
        "200": ("Sales - Shopify", "Revenue"),
        "201": ("Sales - Amazon", "Revenue"),
        "310": ("Cost of Goods Sold", "Direct Costs"),
        "404": ("Merchant Fees", "Expense"),
        "405": ("Amazon Selling Fees", "Expense"),
        "477": ("Wages - Warehouse", "Expense"),
        "478": ("Superannuation", "Expense"),
    }
    xero = [[m, loc, code, accounts[code][0], accounts[code][1], f"{amt:.2f}"]
            for (m, loc, code), amt in sorted(pnl.items()) if abs(amt) >= 0.005]
    write_csv(CLIENT / "xero_profit_and_loss.csv",
              ["month", "tracking_location", "account_code", "account_name", "account_type", "amount"], xero)

    print(f"Shopify lines: {len(shop_lines_export):,} ({len(dupes)} duplicated)  refunds: {len(shop_refunds)}")
    print(f"Stripe txns: {len(stripe):,}  Amazon rows: {len(amz):,}  timesheets: {len(timesheets):,}")
    print(f"Payroll lines: {len(payroll):,}  Xero P&L lines: {len(xero)}")


if __name__ == "__main__":
    main()
