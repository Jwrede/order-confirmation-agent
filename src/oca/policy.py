"""Tolerance policy for supplier order confirmations (the same rules as cap/srv/confirmation-service.js).

The ERP applies these rules to every confirmation it receives. This Python copy is used by the case
generator to label the expected deviations; tests/test_erp.py checks that both give the same result
for the true values of every case.
"""

from __future__ import annotations

import datetime as dt

PRICE_TOLERANCE = 0.01  # relative deviation of the net price per unit
EARLY_DAYS = 5          # a delivery more than 5 days before the requested date is a deviation
KINDS = ("unconfirmed", "rejected", "substitute", "unit", "price", "quantity", "date", "extra", "unknown_item")


def week_friday(week: str) -> dt.date:
    """'2027-W07' -> Friday of that ISO week (a week-only confirmation counts as its last working day)."""
    year, w = week.split("-W")
    return dt.date.fromisocalendar(int(year), int(w), 5)


def effective_date(row: dict, requested: dt.date) -> dt.date | None:
    if row.get("asOrdered"):
        return requested
    if row.get("date"):
        return dt.date.fromisoformat(row["date"])
    if row.get("week"):
        return week_friday(row["week"])
    return None


def deviations(items: list[dict], rows: list[dict]) -> list[tuple[int | None, str]]:
    """items: order items {itemNo, supplierPartNo, unit, netPrice, quantity, deliveryDate};
    rows: confirmation lines {poItemNo, supplierPartNo, unit, price, priceUnit, discountPct, quantity,
    date, week, asOrdered, rejected}. Returns sorted (itemNo or None, kind) pairs."""
    out: set[tuple[int | None, str]] = set()
    known = {it["itemNo"] for it in items}
    for r in rows:
        if r.get("poItemNo") is None:
            out.add((None, "extra"))
        elif r["poItemNo"] not in known:
            out.add((None, "unknown_item"))
    for it in items:
        mine = [r for r in rows if r.get("poItemNo") == it["itemNo"]]
        no = it["itemNo"]
        if not mine:
            out.add((no, "unconfirmed"))
            continue
        if any(r.get("rejected") for r in mine):
            out.add((no, "rejected"))
            continue
        if any((r.get("supplierPartNo") or "").replace(" ", "").upper() not in ("", it["supplierPartNo"].upper()) for r in mine):
            out.add((no, "substitute"))
        if any((r.get("unit") or "") != it["unit"] for r in mine):
            out.add((no, "unit"))
        for r in mine:
            if r.get("price") is None:
                out.add((no, "price"))
                continue
            net = float(r["price"]) * (1 - float(r.get("discountPct") or 0) / 100) / float(r.get("priceUnit") or 1)
            if abs(net - float(it["netPrice"])) / float(it["netPrice"]) > PRICE_TOLERANCE + 1e-9:
                out.add((no, "price"))
        if abs(sum(float(r.get("quantity") or 0) for r in mine) - float(it["quantity"])) > 1e-6:
            out.add((no, "quantity"))
        req = dt.date.fromisoformat(it["deliveryDate"])
        for r in mine:
            d = effective_date(r, req)
            if d is None or d > req or (req - d).days > EARLY_DAYS:
                out.add((no, "date"))
    return sorted(out, key=lambda x: (x[0] is None, x[0] or 0, x[1]))
