"""Generate the synthetic purchase orders (ERP seed) and supplier order confirmations (cases).

Six fictitious suppliers, each with its own document style (German table, English mail, informal
German mail with calendar weeks, table with price per 100 and discount, English reply that quotes the
order, German form). Eight cases per supplier, each with a planned change against the order. The
expected deviations are computed with src/oca/policy.py from the true confirmed values.

Writes cap/db/data/*.csv and data/cases.jsonl. Deterministic: CI runs it and checks `git diff`.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from oca.policy import deviations  # noqa: E402

SUPPLIERS = {
    "S100": ("Kessler Antriebstechnik GmbH", "de_table", [
        ("KA-4471", "Getriebemotor 0,37 kW", "PCE", 412.50), ("KA-4480", "Getriebemotor 0,75 kW", "PCE", 538.00),
        ("KA-1102", "Kupplung elastisch D40", "PCE", 38.90), ("KA-2210", "Zahnriemen HTD 8M-1200", "PCE", 61.20),
        ("KA-3305", "Lagerbock UCP 205", "PCE", 17.45), ("KA-7720", "Frequenzumrichter 1,5 kW", "PCE", 389.00)]),
    "S200": ("Nordlicht Electronics Ltd", "en_mail", [
        ("NL-2201", "Relay module 24 V", "PCE", 3.85), ("NL-3410", "Proximity sensor M12", "PCE", 18.60),
        ("NL-5002", "Power supply 24 V 5 A", "PCE", 42.10), ("NL-6120", "Signal tower LED 3-tier", "PCE", 57.30),
        ("NL-7004", "Cable M12 5-pin 5 m", "PCE", 9.95), ("NL-8800", "Terminal block 4 mm2", "PCE", 0.62)]),
    "S300": ("Brandt Schrauben KG", "de_informal", [
        ("BS-M8x40", "Sechskantschraube M8x40 8.8 verzinkt", "PCE", 0.084), ("BS-M10x60", "Sechskantschraube M10x60 8.8", "PCE", 0.162),
        ("BS-MU-M8", "Sechskantmutter M8", "PCE", 0.021), ("BS-SB-10", "Scheibe 10,5 DIN 125", "PCE", 0.012),
        ("BS-GW-M6", "Gewindestange M6 1 m", "PCE", 0.94), ("BS-DU-8", "Duebel 8x40", "PCE", 0.045)]),
    "S400": ("Veltra Kunststoffe GmbH", "per100_table", [
        ("VK-PP-220", "Gehaeuse PP grau 220x120", "PCE", 186.00), ("VK-PE-050", "Schutzkappe PE 50 mm", "PCE", 24.50),
        ("VK-PA-012", "Kabelverschraubung PA M12", "PCE", 41.00), ("VK-SL-300", "Schlauch PVC 12x2", "MTR", 128.00),
        ("VK-DI-075", "Dichtring EPDM 75", "PCE", 33.80), ("VK-ST-016", "Stopfen PA M16", "PCE", 12.40)]),
    "S500": ("Hollis Fluid Systems", "en_quoted", [
        ("HF-110", "Ball valve DN25 PN40", "PCE", 23.90), ("HF-230", "Check valve DN32", "PCE", 31.40),
        ("HF-415", "Pressure gauge 0-16 bar", "PCE", 12.75), ("HF-520", "Hose assembly 1/2 in 2 m", "PCE", 19.80),
        ("HF-610", "Filter element 25 micron", "PCE", 8.40), ("HF-702", "Solenoid valve 24 V DC", "PCE", 64.00)]),
    "S600": ("Gerber & Sohn Metallbau GmbH", "de_form", [
        ("GS-WK-50", "Winkelkonsole verzinkt 50 mm", "PCE", 14.20), ("GS-FL-200", "Flachstahl 40x5 S235", "MTR", 6.85),
        ("GS-RO-48", "Rohr 48,3x2,6 verzinkt", "MTR", 11.30), ("GS-GI-30", "Gitterrost 30/30 1000x500", "PCE", 78.00),
        ("GS-HA-12", "Halteblech gekantet", "PCE", 9.60), ("GS-TR-80", "Traeger HEA 80", "MTR", 24.70)]),
}

# planned change per case; "+" combines two
PLAN = {
    "S100": ["clean", "as_ordered", "price_up", "date_late1", "split", "rejected", "extra", "price_tol+early"],
    "S200": ["clean", "early", "qty_partial", "substitute", "missing", "week_late", "extra+date_late", "price_tol"],
    "S300": ["week_same", "clean", "week_mid", "qty_round", "price_up", "missing", "date_late1", "as_ordered"],
    "S400": ["clean", "price_tol", "discount_short", "qty_partial", "date_late", "substitute", "early", "rejected"],
    "S500": ["clean", "clean", "qty_partial_rest", "price_up", "date_late1", "rejected", "extra", "price_tol"],
    "S600": ["week_same", "clean", "week_late", "week_mid", "price_up", "qty_partial", "split", "extra"],
}
# second, harder set: missing values, notes outside the table, superseded confirmations, layout noise
HARD = {
    "S100": ["date_tbd", "price_contract", "surcharge", "pagebreak", "pagebreak+price_up", "noyear+date_late1"],
    "S200": ["date_tbd", "price_contract", "surcharge", "superseded_dev", "superseded_clean", "shuffled"],
    "S300": ["per1000", "noyear+date_late1", "date_tbd", "rest_vague", "per1000+price_up", "surcharge"],
    "S400": ["price_contract", "date_tbd", "surcharge", "pagebreak", "discount_hidden", "discount_hidden+price_up"],
    "S500": ["inline_change", "date_tbd", "price_contract", "distractor", "distractor+qty_partial", "surcharge"],
    "S600": ["tagespreis", "date_tbd", "shuffled", "noyear", "shuffled+qty_partial", "surcharge"],
}
RENDER_ONLY = {"pagebreak", "noyear", "shuffled", "discount_hidden", "distractor"}
DISCOUNT = 10.0  # agreed discount of S400 on its list price per 100

UNIT_TEXT = {"de_table": {"PCE": "Stk", "MTR": "m"}, "en_mail": {"PCE": "pcs", "MTR": "m"},
             "de_informal": {"PCE": "Stueck", "MTR": "m"}, "per100_table": {"PCE": "ST", "MTR": "M"},
             "en_quoted": {"PCE": "units", "MTR": "m"}, "de_form": {"PCE": "Stueck", "MTR": "lfm"}}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def de(x: float, dec: int = 2) -> str:
    s = f"{x:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def en(x: float, dec: int = 2) -> str:
    return f"{x:,.{dec}f}"


def qty_de(q: float) -> str:
    return de(q, 0) if q == int(q) else de(q, 1)


def qty_en(q: float) -> str:
    return en(q, 0) if q == int(q) else en(q, 1)


def price_dec(p: float) -> int:
    return 3 if round(p, 2) != p else 2


def d_de(d: dt.date) -> str:
    return d.strftime("%d.%m.%Y")


def d_en(d: dt.date) -> str:
    return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year}"


def iso_week(d: dt.date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def add_workdays(d: dt.date, n: int) -> dt.date:
    step = 1 if n > 0 else -1
    while n:
        d += dt.timedelta(days=step)
        if d.weekday() < 5:
            n -= step
    return d


def next_weekday(d: dt.date, wd: int) -> dt.date:
    return d + dt.timedelta(days=(wd - d.weekday()) % 7)


def make_case(sid, name, fmt, mats, k, plan, rng, po_no, set_name, pos, items, cases):
    muts = plan.split("+")
    order_date = dt.date(2027, 1, 4) + dt.timedelta(days=rng.randrange(0, 20))
    n_items = 3 if "missing" in muts or rng.random() < 0.6 else 2
    chosen = rng.sample(mats, n_items)
    weekday = 2 if "week_mid" in muts else 4 if (fmt == "de_informal" or "week" in plan) else rng.randrange(0, 5)
    base = next_weekday(order_date + dt.timedelta(days=rng.randrange(21, 40)), weekday)
    po_items, rows = [], []
    for j, (part, desc, unit, price) in enumerate(chosen):
        item_no = 10 * (j + 1)
        if fmt == "de_informal":
            qty = rng.choice([1000, 2000, 2500, 5000]) if price < 0.5 else rng.choice([100, 200])
        elif fmt == "per100_table":
            qty = rng.choice([200, 400, 500, 1000]) if unit == "PCE" else rng.choice([100, 250])
        else:
            qty = rng.choice([5, 10, 12, 20, 25, 40, 50, 100]) if price > 5 else rng.choice([200, 500, 1000])
        if fmt == "per100_table":
            net = round(price * (1 - DISCOUNT / 100) / 100, 4)
            ab_price, price_unit, disc = price, 100, DISCOUNT
        else:
            net, ab_price, price_unit, disc = price, price, 1, 0.0
        deliv = base if j == 0 else next_weekday(base + dt.timedelta(days=7 * rng.randrange(0, 2)), weekday)
        po_items.append({"itemNo": item_no, "description": desc, "supplierPartNo": part, "unit": unit,
                         "quantity": qty, "netPrice": net, "deliveryDate": deliv.isoformat()})
        use_week = fmt == "de_informal" or (fmt == "de_form" and "week" in plan)
        rows.append({"poItemNo": item_no, "supplierPartNo": part, "description": desc, "unit": unit,
                     "price": ab_price, "priceUnit": price_unit, "discountPct": disc, "quantity": qty,
                     "date": None if use_week else deliv.isoformat(),
                     "week": iso_week(deliv) if use_week else None, "asOrdered": False, "rejected": False})
    target = rng.randrange(len(rows))
    old_rows = None
    r = rows[target]
    it = po_items[target]
    req = dt.date.fromisoformat(it["deliveryDate"])
    for m in muts:
        if m == "as_ordered":
            for x in rows:
                x.update(date=None, week=None, asOrdered=True)
        elif m == "price_tol":
            dec = 3 if r["price"] < 1 else 2
            old = r["price"]
            r["price"] = round(old * 1.004, dec)
            if r["price"] == old:
                r["price"] = round(old + 10 ** -dec, dec)
        elif m == "early":
            r.update(date=add_workdays(req, -rng.choice([2, 3])).isoformat(), week=None)
        elif m == "price_up":
            r["price"] = round(r["price"] * rng.choice([1.03, 1.05, 1.08]), 3 if r["price"] < 1 else 2)
        elif m == "discount_short":
            r["discountPct"] = 5.0
        elif m == "qty_partial":
            r["quantity"] = int(it["quantity"] * 0.6)
        elif m == "qty_partial_rest":
            q1 = int(it["quantity"] * 0.6)
            later = add_workdays(req, 15)
            rows.insert(target + 1, dict(r, quantity=it["quantity"] - q1, date=later.isoformat(), week=None))
            r["quantity"] = q1
        elif m == "qty_round":
            it["quantity"] = 2400
            r["quantity"] = 2500
        elif m == "date_late1":
            if r["week"]:
                r.update(week=None)
            r["date"] = add_workdays(req, 1).isoformat()
        elif m == "date_late":
            r["date"] = (req + dt.timedelta(days=rng.choice([7, 10, 14]))).isoformat()
        elif m == "week_late":
            r.update(date=None, week=iso_week(req + dt.timedelta(days=7)))
        elif m in ("week_same", "week_mid"):
            for x, y in zip(rows, po_items):
                x.update(date=None, week=iso_week(dt.date.fromisoformat(y["deliveryDate"])))
        elif m == "split":
            q1 = it["quantity"] // 2
            later = req + dt.timedelta(days=14)
            second = dict(r, quantity=it["quantity"] - q1)
            if r["week"]:
                second["week"] = iso_week(later)
            else:
                second["date"] = later.isoformat()
            rows.insert(target + 1, second)
            r["quantity"] = q1
        elif m == "rejected":
            r.update(rejected=True, quantity=0, date=None, week=None)
        elif m == "substitute":
            r["supplierPartNo"] = r["supplierPartNo"] + "-B"
            r["description"] = r["description"] + " (Nachfolgetyp)" if fmt.startswith("de") or fmt == "per100_table" else r["description"] + " (successor type)"
        elif m == "extra":
            rows.append({"poItemNo": None, "supplierPartNo": "", "description": "freight", "unit": "PCE",
                         "price": 45.0, "priceUnit": 1, "discountPct": 0.0, "quantity": 1, "date": None,
                         "week": None, "asOrdered": False, "rejected": False})
        elif m == "missing":
            rows.pop(target)
        elif m == "date_tbd":
            r.update(date=None, week=None)
        elif m in ("price_contract", "tagespreis"):
            r["price"] = None
        elif m == "surcharge":
            rows.append({"poItemNo": None, "supplierPartNo": "", "description": "surcharge", "unit": "PCE",
                         "price": None, "priceUnit": 1, "discountPct": 0.0, "quantity": 1, "date": None,
                         "week": None, "asOrdered": False, "rejected": False})
        elif m in ("superseded_dev", "inline_change"):
            old_rows = [dict(x) for x in rows]
            r.update(week=None, date=add_workdays(req, 1 if m == "superseded_dev" else 5).isoformat())
        elif m == "superseded_clean":
            old_rows = [dict(x) for x in rows]
            old_rows[target]["price"] = round(r["price"] * 1.06, 2)
        elif m == "per1000":
            for x in rows:
                x.update(price=round(x["price"] * 1000, 2), priceUnit=1000)
        elif m == "rest_vague":
            q1 = int(it["quantity"] * 0.6)
            rows.insert(target + 1, dict(r, quantity=it["quantity"] - q1, date=None, week=None))
            r["quantity"] = q1
        elif m in RENDER_ONLY:
            pass
        elif m != "clean":
            raise ValueError(m)
    po_id = str(po_no)
    pos.append({"ID": po_id, "supplier_ID": sid, "orderDate": order_date.isoformat(), "currency": "EUR"})
    for x in po_items:
        items.append({"po_ID": po_id, **x})
    doc_no = {"S100": f"AB-27-{412 + k * 7:05d}", "S200": f"OA-{77812 + k * 13}", "S300": f"BS-{2027}-{310 + k}",
              "S400": f"2027-AB-{1093 + k * 5}", "S500": f"HFS-{5532 + k * 3}", "S600": f"GS/AB/27/{118 + k * 2}"}[sid]
    conf_date = order_date + dt.timedelta(days=rng.randrange(1, 4))
    text = render(fmt, name, po_id, order_date, conf_date, doc_no, po_items, rows, muts, rng, old_rows)
    expected = deviations(po_items, rows)
    cases.append({"id": f"C{len(cases) + 1:03d}", "set": set_name, "supplier": sid, "format": fmt, "plan": plan, "po": po_id,
                  "document_number": doc_no, "text": text,
                  "truth": [{k2: v for k2, v in x.items() if k2 != "description"} for x in rows],
                  "expected": {"outcome": "review" if expected else "posted",
                               "deviations": [list(d) for d in expected]}})


def build():
    rng = random.Random(20271)
    suppliers, pos, items, cases = [], [], [], []
    po_no = 4500010000
    for sid, (name, fmt, mats) in SUPPLIERS.items():
        suppliers.append({"ID": sid, "name": name})
        for k, plan in enumerate(PLAN[sid]):
            po_no += 1
            make_case(sid, name, fmt, mats, k, plan, rng, po_no, "base", pos, items, cases)
    rng = random.Random(20272)
    for sid, (name, fmt, mats) in SUPPLIERS.items():
        for k, plan in enumerate(HARD[sid]):
            po_no += 1
            make_case(sid, name, fmt, mats, k + 8, plan, rng, po_no, "hard", pos, items, cases)
    return suppliers, pos, items, cases



def render(fmt, name, po, order_date, conf_date, doc_no, items, rows, muts, rng, old_rows=None) -> str:
    unit = UNIT_TEXT[fmt]
    by_item = {it["itemNo"]: it for it in items}
    domain = name.split()[0].lower().replace("&", "")
    surcharges = [r for r in rows if r["poItemNo"] is None and r["price"] is None]
    rows = [r for r in rows if not any(r is x for x in surcharges)]
    show = rows
    if "shuffled" in muts:
        show = list(rows)
        rng.shuffle(show)

    def dd(iso):
        d = dt.date.fromisoformat(iso)
        return d.strftime("%d.%m.") if "noyear" in muts else d_de(d)

    def page_break(header):
        return ["", "Seite 1 von 2", "\f", f"{name} - Auftragsbestaetigung {doc_no} - Seite 2 von 2", "", header]

    def when_de(r):
        if r["asOrdered"]:
            return "wie bestellt"
        if r["week"]:
            y, w = r["week"].split("-W")
            return f"KW {w}/{y}"
        if not r["date"]:
            return "folgt"
        return dd(r["date"])

    def when_en(r):
        if r["asOrdered"]:
            return "as requested"
        if r["week"]:
            return f"CW {int(r['week'].split('-W')[1])}/{r['week'][:4]}"
        if not r["date"]:
            return "to be advised"
        return d_en(dt.date.fromisoformat(r["date"]))

    if fmt == "de_table":
        out = [f"Von: Auftragsabwicklung <ab@{domain}-antriebe.example>",
               f"Betreff: Auftragsbestaetigung {doc_no} zu Ihrer Bestellung {po}", "",
               "Sehr geehrte Damen und Herren,", "", "anbei unsere Auftragsbestaetigung.", "",
               f"AUFTRAGSBESTAETIGUNG Nr. {doc_no}                 Datum: {d_de(conf_date)}",
               f"Ihre Bestellung: {po} vom {d_de(order_date)}", "",
               f"{'Pos':<4} {'Ihre Pos':<9} {'Artikel-Nr.':<12} {'Bezeichnung':<34} {'Menge':>7} {'ME':<4} {'Preis/ME EUR':>12}  Liefertermin"]
        header = out[-1]
        for i, r in enumerate(rows, 1):
            if "pagebreak" in muts and i == 2:
                out += page_break(header)
            if r["poItemNo"] is None:
                out.append(f"{i:<4} {'':<9} {'':<12} {'Frachtkostenpauschale':<34} {'1':>7} {'':<4} {de(r['price']):>12}")
            elif r["rejected"]:
                out.append(f"{i:<4} {r['poItemNo']:<9} {r['supplierPartNo']:<12} {r['description']:<34}   entfaellt, Artikel nicht mehr lieferbar")
            else:
                price = "lt. Rahmenvertrag" if r["price"] is None else de(r["price"], price_dec(r["price"]))
                out.append(f"{i:<4} {r['poItemNo']:<9} {r['supplierPartNo']:<12} {r['description']:<34} {qty_de(r['quantity']):>7} "
                           f"{unit[r['unit']]:<4} {price:>12}  {when_de(r)}")
        if surcharges:
            out += ["", "Hinweis: Auf alle Positionen berechnen wir einen Energiekostenzuschlag von 4 %."]
        out += ["", "Lieferung frei Haus, Zahlungsbedingungen: 30 Tage netto.", "Es gelten unsere Allgemeinen Geschaeftsbedingungen.",
                "", "Mit freundlichen Gruessen", "Auftragsabwicklung", name]
        return "\n".join(out) + "\n"

    if fmt == "en_mail":
        out = [f"From: Order Desk <orders@{domain}-electronics.example>",
               f"Subject: RE: Purchase order {po} - order acknowledgement {doc_no}", "", "Dear purchasing team,", "",
               f"thank you for your purchase order {po} dated {d_en(order_date)}. We acknowledge it under our reference {doc_no} as follows:", ""]
        if old_rows:
            out[-2] = out[-2].replace(" as follows:", " as follows. This acknowledgement replaces our acknowledgement of yesterday (see below):")
        seen = set()
        for r in show:
            if r["poItemNo"] is None:
                continue
            no = r["poItemNo"]
            ref = f"Item {r['supplierPartNo']}" if "shuffled" in muts else f"Your line {no}"
            if r["rejected"]:
                out.append(f"- Your line {no} ({r['supplierPartNo']}): we regret that we cannot supply this item, it has been discontinued.")
            elif no in seen:
                continue
            else:
                seen.add(no)
                mine = [x for x in rows if x["poItemNo"] == no]
                total = sum(x["quantity"] for x in mine)
                sched = " and ".join(f"{qty_en(x['quantity'])} {unit[x['unit']]} on {when_en(x)}" for x in mine) if len(mine) > 1 else f"delivery {when_en(r)}"
                price = "at the price of our frame agreement" if r["price"] is None else f"at EUR {en(r['price'], price_dec(r['price']))} per unit"
                if "shuffled" in muts:
                    out.append(f"- {ref} ({r['description']}): {qty_en(total)} {unit[r['unit']]} {price}, {sched}")
                else:
                    out.append(f"- {ref}: {qty_en(total)} {unit[r['unit']]} {r['supplierPartNo']} ({r['description']}) {price}, {sched}")
        if any(r["poItemNo"] is None for r in rows):
            out += ["", "Please note that a handling and freight charge of EUR 45.00 applies to this order."]
        if surcharges:
            out += ["", "Please note that an energy surcharge of 4 % applies to all lines of this order."]
        out += ["", "Kind regards", "Order Desk", name]
        if old_rows:
            out += ["", "-----Original Message-----", f"From: Order Desk <orders@{domain}-electronics.example>",
                    f"Subject: order acknowledgement {doc_no} (previous version)", ""]
            for r in old_rows:
                out.append(f"- Your line {r['poItemNo']}: {qty_en(r['quantity'])} {unit[r['unit']]} {r['supplierPartNo']} at EUR "
                           f"{en(r['price'], price_dec(r['price']))} per unit, delivery {when_en(r)}")
        return "\n".join(out) + "\n"

    if fmt == "de_informal":
        out = [f"Von: Jana Brandt <j.brandt@{domain}-schrauben.example>", f"Betreff: AW: Bestellung {po}", "", "Hallo zusammen,", "",
               f"danke fuer die Bestellung {po}, hier kurz unsere Bestaetigung (unsere Nr. {doc_no}):", ""]
        done = set()
        for r in rows:
            if r["poItemNo"] in done:
                continue
            if r["priceUnit"] == 1000:
                p = f"{de(r['price'])} EUR je 1.000 Stueck"
            else:
                p = f"{de(r['price'], 3 if r['price'] < 1 else 2)} EUR je Stueck"
            if r["asOrdered"]:
                w = "Liefertermin wie bestellt"
            elif r["week"]:
                w = f"Lieferung in KW {int(r['week'].split('-W')[1])}"
            elif not r["date"]:
                w = "Termin folgt"
            else:
                w = f"Lieferung am {dd(r['date'])}"
            line = f"Pos. {r['poItemNo']}, {r['supplierPartNo']} {r['description']}: {qty_de(r['quantity'])} Stueck zu {p}, {w}."
            rest = [x for x in rows if x["poItemNo"] == r["poItemNo"] and x is not r]
            if rest:
                done.add(r["poItemNo"])
                line += f" Den Rest ({qty_de(rest[0]['quantity'])} Stueck) liefern wir nach Wareneingang bei uns."
            if "qty_round" in muts and r["quantity"] == 2500:
                line += " Wir liefern nur in vollen Kartons zu 500 Stueck, daher aufgerundet."
            out.append(line)
        if surcharges:
            out += ["", "Achtung: ab sofort kommt ein Legierungszuschlag von 3,5 % auf alle Positionen dazu."]
        out += ["", "Viele Gruesse", "Jana Brandt", name, "Telefon 0000 000000"]
        return "\n".join(out) + "\n"

    if fmt == "per100_table":
        out = [f"Von: Vertrieb Innendienst <innendienst@{domain}.example>", f"Betreff: Auftragsbestaetigung {doc_no}", "",
               "Guten Tag,", "", "wir bestaetigen Ihren Auftrag wie folgt.", "",
               f"Auftragsbestaetigung {doc_no}", f"Bestellnummer Kunde: {po}", f"Belegdatum: {d_de(conf_date)}", "",
               "Pos | Kd.-Pos | Material | Text | Menge | ME | Listenpreis je 100 ME EUR | Rabatt | Termin"]
        hidden = "discount_hidden" in muts
        if hidden:
            out[-1] = "Pos | Kd.-Pos | Material | Text | Menge | ME | Listenpreis je 100 ME EUR | Termin"
        header = out[-1]
        for i, r in enumerate(rows, 1):
            if "pagebreak" in muts and i == 2:
                out += page_break(header)
            if r["rejected"]:
                out.append(f"{i} | {r['poItemNo']} | {r['supplierPartNo']} | {r['description']} | 0 | {unit[r['unit']]} | - | - | storniert, nicht lieferbar")
                continue
            when = "wie bestellt" if r["asOrdered"] else r["date"] if r["date"] else when_de(r)
            price = "lt. Kontrakt" if r["price"] is None else de(r["price"])
            disc = "" if hidden else f"{'-' if r['price'] is None else de(r['discountPct'], 0) + ' %'} | "
            out.append(f"{i} | {r['poItemNo']} | {r['supplierPartNo']} | {r['description']} | {qty_de(r['quantity'])} | {unit[r['unit']]} | "
                       f"{price} | {disc}{when}")
        if hidden:
            out += ["", f"Auf alle Positionen gewaehren wir {de(DISCOUNT, 0)} % Rabatt."]
        if surcharges:
            out += ["", "Hinweis: Wir berechnen einen Energiekostenzuschlag von 4 % auf den Warenwert."]
        out += ["", "Preise netto zzgl. MwSt. Lieferbedingung: FCA Werk.", "", "Freundliche Gruesse", "Vertrieb Innendienst", name]
        return "\n".join(out) + "\n"

    if fmt == "en_quoted":
        changed = [r for r in rows if r["poItemNo"] is None or r["rejected"] or
                   r != base_row(by_item[r["poItemNo"]], r)]
        out = [f"From: Sales Team <sales@{domain}-fluid.example>", f"Subject: RE: PO {po}", "", "Hello,", ""]
        inline = "inline_change" in muts
        if inline:
            out.append(f"we confirm your purchase order {po}; please see our change marked in your order below. "
                       f"Our order acknowledgement number is {doc_no}.")
            changed = []
        elif not changed:
            out.append(f"we confirm your purchase order {po} as placed. Our order acknowledgement number is {doc_no}.")
        else:
            out.append(f"we confirm your purchase order {po} with the following changes (order acknowledgement {doc_no}):")
            out.append("")
            done = set()
            for r in rows:
                if r["poItemNo"] is None:
                    out.append("- We have to add a freight charge of EUR 45.00 for this shipment.")
                    continue
                if r["price"] is None:
                    out.append(f"- Line {r['poItemNo']}: the price is according to our 2027 price list.")
                    done.add(r["poItemNo"])
                    continue
                if not r["date"] and not r["rejected"]:
                    out.append(f"- Line {r['poItemNo']}: delivery date to be advised.")
                    done.add(r["poItemNo"])
                    continue
                no, it = r["poItemNo"], by_item[r["poItemNo"]]
                if no in done:
                    continue
                mine = [x for x in rows if x["poItemNo"] == no]
                if r["rejected"]:
                    out.append(f"- Line {no}: this item is no longer available, we cannot deliver it.")
                elif len(mine) > 1:
                    out.append(f"- Line {no}: only {qty_en(mine[0]['quantity'])} units are available by the requested date; the remaining "
                               f"{qty_en(mine[1]['quantity'])} units follow on {when_en(mine[1])}.")
                elif r["price"] != it["netPrice"]:
                    out.append(f"- Line {no}: due to material costs the unit price is now EUR {en(r['price'])}.")
                elif r["date"] != it["deliveryDate"]:
                    out.append(f"- Line {no}: delivery moves to {when_en(r)}.")
                elif r["quantity"] != it["quantity"]:
                    out.append(f"- Line {no}: we can only supply {qty_en(r['quantity'])} units.")
                else:
                    continue
                done.add(no)
            out += ["", "All other lines as ordered."]
        if surcharges:
            out += ["", "Please note: an energy surcharge of 4 % applies to all lines."]
        if "distractor" in muts:
            out += ["", "New in our range: HF-115 ball valve DN25 stainless steel, EUR 31.20 per unit, 50 units in stock, "
                    "delivery within 10 days. Our customer service is closed from 24 Dec 2026 to 01 Jan 2027."]
        out += ["", "Best regards", "Sales Team", name, "", "-----Original Message-----", f"Purchase order {po} of {d_en(order_date)}"]
        for it in items:
            line = (f"Line {it['itemNo']}  {it['supplierPartNo']}  {it['description']}  quantity {qty_en(it['quantity'])} {it['unit']}  "
                    f"price EUR {en(it['netPrice'])}  delivery {it['deliveryDate']}")
            if inline:
                new = next(r for r in rows if r["poItemNo"] == it["itemNo"])
                if new["date"] != it["deliveryDate"]:
                    line += f"   >>> NEW DELIVERY DATE {new['date']}"
            out.append(line)
        return "\n".join(out) + "\n"

    if fmt == "de_form":
        out = [f"Von: Buero <buero@{domain}-metallbau.example>", f"Betreff: Ihre Bestellung {po}", "",
               f"{name} - Auftragsbestaetigung", "", f"Unser Zeichen: {doc_no}        Ihr Zeichen: Bestellung {po}", "",
               "Wir bestaetigen dankend:", ""]
        for r in show:
            if r["poItemNo"] is None:
                out += ["Zusaetzlich: Verpackung und Fracht pauschal 45,00 EUR", ""]
                continue
            price = "Tagespreis am Liefertag" if r["price"] is None else f"{de(r['price'])} EUR"
            head = (f"Art. {r['supplierPartNo']} {r['description']}" if "shuffled" in muts
                    else f"Ihre Position {r['poItemNo']} - Art. {r['supplierPartNo']} {r['description']}")
            out += [head, f"   Menge: {qty_de(r['quantity'])} {unit[r['unit']]}   Einzelpreis: {price}   Liefertermin: {when_de(r)}", ""]
        if surcharges:
            out += ["Zuzueglich Materialteuerungszuschlag 3,5 % auf alle Positionen.", ""]
        out += ["Mit freundlichen Gruessen", name]
        return "\n".join(out) + "\n"
    raise ValueError(fmt)


def base_row(it, r):
    """The row the supplier would send for an unchanged order item (used to find changed lines)."""
    return dict(r, supplierPartNo=it["supplierPartNo"], unit=it["unit"], price=it["netPrice"], priceUnit=1, discountPct=0.0,
                quantity=it["quantity"], date=it["deliveryDate"], week=None, asOrdered=False, rejected=False)


def write_csv(path: Path, rows: list[dict]):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter=";", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    suppliers, pos, items, cases = build()
    data = ROOT / "cap" / "db" / "data"
    data.mkdir(parents=True, exist_ok=True)
    write_csv(data / "oca-Suppliers.csv", suppliers)
    write_csv(data / "oca-PurchaseOrders.csv", pos)
    write_csv(data / "oca-PurchaseOrderItems.csv", items)
    with (ROOT / "data" / "cases.jsonl").open("w") as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n")
    n_review = sum(c["expected"]["outcome"] == "review" for c in cases)
    print(f"{len(cases)} cases ({len(cases) - n_review} without deviation, {n_review} with), {len(items)} order items")


if __name__ == "__main__":
    main()
