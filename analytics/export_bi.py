"""Simulate six months of warehouse activity through the real service and export star-schema CSVs for Power BI.

Run from the repo root:
    python analytics/export_bi.py                 # writes analytics/data/*.csv and prints KPI totals
    python analytics/export_bi.py --days 90 --seed 7 --out /tmp/bi

Everything goes through InventoryService and TelemetryGateway, so the same rules apply as in production: stock never
goes negative, every change lands in movements and the audit chain, and sensor mismatches raise alerts. Purchase orders
are the one thing simulated here only: the core schema has no PO table, so the script tracks them itself.

Standard library only, like the rest of the repo.
"""
import argparse, csv, math, os, random, sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventory.db import connect
from inventory.service import InventoryService
from inventory.telemetry import TelemetryGateway

START = date(2026, 6, 1)
DAY = 86400

# name, nominal lead days, chance a delivery runs late, max days late
SUPPLIERS = [
    ("Volt Components", 5, 0.10, 2),
    ("NetLink Distributors", 3, 0.05, 1),
    ("SafeGuard Industrial", 7, 0.30, 4),
    ("Precision Tools Co", 10, 0.15, 3),
]

# sku, name, category, supplier index, unit cost, unit weight kg, reorder point, mean daily demand
PRODUCTS = [
    ("SKU-001", "PLC Relay Module", "Automation", 0, 12.50, 0.20, 15, 1.8),
    ("SKU-002", "Ethernet Cable 5m", "Networking", 1, 2.10, 0.10, 30, 4.5),
    ("SKU-003", "Industrial Proximity Sensor", "Automation", 0, 45.00, 0.50, 10, 0.9),
    ("SKU-004", "Contactor 32A", "Electrical", 0, 18.75, 0.45, 12, 1.4),
    ("SKU-005", "MCB 16A Single Pole", "Electrical", 0, 4.20, 0.12, 40, 5.2),
    ("SKU-006", "Cable Tray 2m", "Electrical", 3, 9.80, 2.40, 20, 1.6),
    ("SKU-007", "Managed Switch 8-Port", "Networking", 1, 88.00, 0.90, 5, 0.4),
    ("SKU-008", "Fibre Patch Cord 2m", "Networking", 1, 3.60, 0.05, 25, 3.1),
    ("SKU-009", "Safety Helmet", "Safety", 2, 6.50, 0.40, 30, 2.8),
    ("SKU-010", "Insulated Gloves Class 0", "Safety", 2, 14.20, 0.30, 20, 2.0),
    ("SKU-011", "Arc Flash Face Shield", "Safety", 2, 39.00, 0.60, 6, 0.5),
    ("SKU-012", "Lockout Tagout Kit", "Safety", 2, 52.00, 1.20, 4, 0.3),
    ("SKU-013", "Digital Multimeter", "Tools", 3, 34.00, 0.35, 8, 0.6),
    ("SKU-014", "Insulated Screwdriver Set", "Tools", 3, 21.50, 0.70, 10, 0.8),
    ("SKU-015", "Crimping Tool", "Tools", 3, 27.00, 0.55, 6, 0.5),
    ("SKU-016", "Cable Ties Pack of 100", "Consumables", 1, 1.40, 0.15, 60, 7.5),
    ("SKU-017", "Heat Shrink Assortment", "Consumables", 1, 5.90, 0.20, 25, 2.6),
    ("SKU-018", "Electrical Tape Roll", "Consumables", 0, 0.90, 0.06, 80, 9.0),
    ("SKU-019", "VFD 2.2kW Drive", "Automation", 0, 210.00, 2.80, 3, 0.2),
    ("SKU-020", "HMI Touch Panel 7in", "Automation", 0, 165.00, 1.10, 3, 0.25),
    ("SKU-021", "Terminal Block 10-Way", "Electrical", 0, 2.80, 0.08, 50, 6.0),
    ("SKU-022", "DIN Rail 1m", "Electrical", 3, 3.30, 0.35, 30, 2.4),
    ("SKU-023", "RJ45 Connectors Pack of 50", "Networking", 1, 6.80, 0.12, 20, 1.9),
    ("SKU-024", "Safety Goggles", "Safety", 2, 4.70, 0.08, 30, 2.5),
]
WEEKDAY_FACTOR = [1.15, 1.10, 1.05, 1.05, 1.00, 0.55, 0.30]   # Mon..Sun: site work slows at the weekend
SHRINK_CHANCE = 0.004                                          # per SKU per day: a theft or spill a sensor catches


def ts_of(d):
    return datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp()


def poisson(rng, lam):
    """Knuth's method; fine for the small daily rates used here."""
    if lam <= 0:
        return 0
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def build(days=183, seed=42):
    """Run the simulation. Returns (service, purchase_orders, first_day, initial_qty)."""
    rng = random.Random(seed)
    svc = InventoryService(connect())
    gw = TelemetryGateway(svc)
    sup_ids = [svc.add_supplier(n, lead) for n, lead, _, _ in SUPPLIERS]
    initial = {}
    for i, (sku, name, cat, s, cost, wt, rop, mean) in enumerate(PRODUCTS):
        qty = int(mean * 25) + rop                        # start with roughly a month of stock
        svc.add_product(sku, name, cat, qty, rop, cost, wt, f"BIN-{i + 1:02d}", sup_ids[s])
        initial[sku] = qty
    meta = {p[0]: p for p in PRODUCTS}

    open_po, pos = {}, []
    for n in range(days):
        d = START + timedelta(days=n)
        t = ts_of(d)
        season = 1.0 + 0.15 * math.sin(2 * math.pi * n / 90)   # a gentle quarterly cycle

        # 1. deliveries due today
        for sku, po in list(open_po.items()):
            if po["received_date"] == d:
                svc.adjust_stock(sku, po["qty"], "receipt", "receiving", ts=t)
                pos.append(po)
                del open_po[sku]

        # 2. demand; a sale is capped at what's on the shelf
        for sku, *_rest in PRODUCTS:
            want = poisson(rng, meta[sku][7] * WEEKDAY_FACTOR[d.weekday()] * season)
            ship = min(want, svc.get(sku)["qty"])
            if ship:
                svc.adjust_stock(sku, -ship, "sale", "dispatch", ts=t + 3600)

        # 3. occasional shrinkage: the bin sensor reads low, the gateway alerts, a cycle count writes it off
        for sku, *_rest in PRODUCTS:
            p = svc.get(sku)
            if p["qty"] > 4 and rng.random() < SHRINK_CHANCE:
                lost = rng.randint(2, min(8, p["qty"]))
                msg = {"bin_id": p["bin_id"], "weight": (p["qty"] - lost) * p["unit_weight"],
                       "ts": t + 7200, "edge_anomaly": lost >= 5}
                gw.ingest(msg)
                svc.adjust_stock(sku, -lost, "shrinkage write-off", "cycle_count", ts=t + 7300)

        # 4. raise purchase orders from the service's own reorder logic
        for s in svc.reorder_suggestions(now=t + 8000):
            sku = s["sku"]
            if sku in open_po:
                continue
            _, nominal, late_p, late_max = SUPPLIERS[meta[sku][3]]
            late = rng.randint(1, late_max) if rng.random() < late_p else 0
            open_po[sku] = {"po_id": f"PO-{len(pos) + len(open_po) + 1:04d}", "sku": sku,
                            "supplier_id": sup_ids[meta[sku][3]], "order_date": d,
                            "expected_date": d + timedelta(days=nominal),
                            "received_date": d + timedelta(days=nominal + late),
                            "qty": max(s["order_qty"], meta[sku][6])}
    # orders still open at the end are exported with no received date
    for po in open_po.values():
        pos.append(dict(po, received_date=None))
    return svc, pos, START, initial


def tables(svc, pos, first_day, days, initial):
    """Turn the database into star-schema rows. Returns {table_name: (header, rows)}."""
    conn = svc.conn
    to_day = lambda ts: datetime.fromtimestamp(ts, timezone.utc).date()
    products = conn.execute("SELECT * FROM products ORDER BY sku").fetchall()
    cost = {p["sku"]: p["unit_cost"] for p in products}
    out = {}

    out["dim_product"] = (["SKU", "ProductName", "Category", "SupplierID", "UnitCost", "UnitWeightKg",
                           "ReorderPoint", "BinID"],
                          [[p["sku"], p["name"], p["category"], p["supplier_id"], p["unit_cost"],
                            p["unit_weight"], p["reorder_point"], p["bin_id"]] for p in products])
    out["dim_supplier"] = (["SupplierID", "SupplierName", "LeadDays"],
                           [[r["id"], r["name"], r["lead_days"]] for r in
                            conn.execute("SELECT * FROM suppliers ORDER BY id")])
    dates = [first_day + timedelta(days=i) for i in range(days)]
    out["dim_date"] = (["Date", "Year", "MonthNo", "Month", "YearMonth", "WeekNo", "Weekday", "WeekdayNo",
                        "IsWeekend"],
                       [[d.isoformat(), d.year, d.month, d.strftime("%b"), d.strftime("%Y-%m"),
                         d.isocalendar()[1], d.strftime("%a"), d.isoweekday(), d.weekday() >= 5] for d in dates])

    kind = {"sale": "Sale", "receipt": "Receipt", "shrinkage write-off": "Write-off"}
    mov, flow = [], defaultdict(lambda: [0, 0])          # (day, sku) -> [in, out]
    for r in conn.execute("SELECT * FROM movements ORDER BY id"):
        d = to_day(r["ts"])
        mov.append([r["id"], d.isoformat(), r["sku"], kind.get(r["reason"], r["reason"]), r["delta"],
                    abs(r["delta"]), round(abs(r["delta"]) * cost[r["sku"]], 2), r["user"]])
        flow[(d, r["sku"])][0 if r["delta"] > 0 else 1] += abs(r["delta"])
    out["fact_movements"] = (["MovementID", "Date", "SKU", "MovementType", "Delta", "Units", "ValueAtCost",
                              "User"], mov)

    daily = []
    for p in products:
        qty = initial[p["sku"]]
        for d in dates:
            i, o = flow.get((d, p["sku"]), (0, 0))
            opening, qty = qty, qty + i - o
            daily.append([d.isoformat(), p["sku"], opening, i, o, qty, round(qty * p["unit_cost"], 2),
                          qty == 0])
    out["fact_daily_stock"] = (["Date", "SKU", "OpeningQty", "UnitsIn", "UnitsOut", "ClosingQty",
                                "ClosingValue", "IsStockout"], daily)

    alerts = []
    for r in conn.execute("SELECT * FROM alerts ORDER BY id"):
        diff = ""
        if r["detail"] and "diff=" in r["detail"]:
            diff = int(r["detail"].split("diff=")[1])
        alerts.append([r["id"], to_day(r["ts"]).isoformat(), r["sku"], r["bin_id"], r["kind"], diff])
    out["fact_alerts"] = (["AlertID", "Date", "SKU", "BinID", "AlertKind", "UnitDiff"], alerts)

    po_rows = []
    for po in sorted(pos, key=lambda x: x["po_id"]):
        rec = po["received_date"]
        po_rows.append([po["po_id"], po["sku"], po["supplier_id"], po["order_date"].isoformat(),
                        po["expected_date"].isoformat(), rec.isoformat() if rec else "", po["qty"],
                        round(po["qty"] * cost[po["sku"]], 2),
                        (rec - po["order_date"]).days if rec else "",
                        (rec <= po["expected_date"]) if rec else "", "Received" if rec else "Open"])
    out["fact_purchase_orders"] = (["POID", "SKU", "SupplierID", "OrderDate", "ExpectedDate", "ReceivedDate",
                                    "Qty", "ValueAtCost", "ActualLeadDays", "OnTime", "Status"], po_rows)

    end_ts = ts_of(dates[-1]) + DAY - 1
    sugg = svc.reorder_suggestions(now=end_ts)
    out["reorder_suggestions"] = (["SKU", "ProductName", "Qty", "DailyDemand", "DaysOfCover", "OrderQty"],
                                  [[s["sku"], s["name"], s["qty"], s["daily_demand"],
                                    "" if s["days_of_cover"] is None else s["days_of_cover"], s["order_qty"]]
                                   for s in sugg])
    return out


def write(out, folder):
    os.makedirs(folder, exist_ok=True)
    for name, (header, rows) in out.items():
        with open(os.path.join(folder, name + ".csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)


def kpis(out):
    """The headline numbers the dashboard should show for the full period; handy for checking the DAX."""
    mov = out["fact_movements"][1]
    units = lambda t: sum(r[5] for r in mov if r[3] == t)
    sold, written = units("Sale"), units("Write-off")
    daily = out["fact_daily_stock"][1]
    last = out["dim_date"][1][-1][0]
    days = len(out["dim_date"][1])
    closing_units = sum(r[5] for r in daily if r[0] == last)
    by_day = defaultdict(float)
    for r in daily:
        by_day[r[0]] += r[6]
    pos = [r for r in out["fact_purchase_orders"][1] if r[10] == "Received"]
    products = out["dim_product"][1]
    closing = {r[1]: r[5] for r in daily if r[0] == last}
    return {
        "Units Sold": sold,
        "Sales Value at Cost": round(sum(r[6] for r in mov if r[3] == "Sale"), 2),
        "Closing Stock Units": closing_units,
        "Closing Stock Value": round(by_day[last], 2),
        "Days of Cover": round(closing_units / (sold / days), 1) if sold else None,
        "Stockout Rate %": round(100 * sum(1 for r in daily if r[7]) / len(daily), 2),
        "Inventory Turnover (period)": round(sum(r[6] for r in mov if r[3] == "Sale") /
                                             (sum(by_day.values()) / len(by_day)), 2),
        "Units Written Off": written,
        "Shrinkage %": round(100 * written / (sold + written), 2) if sold + written else 0,
        "Shrinkage Alerts": sum(1 for r in out["fact_alerts"][1] if r[4] == "shrinkage"),
        "PO On-Time %": round(100 * sum(1 for r in pos if r[9]) / len(pos), 1) if pos else None,
        "Avg Lead Time Days": round(sum(r[8] for r in pos) / len(pos), 1) if pos else None,
        "Items At/Below Reorder Point": sum(1 for p in products if closing[p[0]] <= p[6]),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=183)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
    a = ap.parse_args()
    svc, pos, first, initial = build(a.days, a.seed)
    out = tables(svc, pos, first, a.days, initial)
    write(out, a.out)
    print(f"Wrote {len(out)} tables to {a.out}")
    for name, (_, rows) in out.items():
        print(f"  {name:22s} {len(rows):>6} rows")
    print("Audit chain intact:", svc.audit.verify())
    print("\nKPIs for the full period:")
    for k, v in kpis(out).items():
        print(f"  {k:30s} {v}")


if __name__ == "__main__":
    main()
