"""Evidence check: every value the model transcribed must occur in the supplier's document.

This is a deterministic check on the model output, run before anything goes to the ERP. It catches
values the model took from somewhere else (for example from the purchase order in its prompt) or
made up. It does not prove that a value belongs to the right line.
"""

from __future__ import annotations

import datetime as dt
import re

MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
AS_ORDERED = re.compile(r"wie bestellt|as requested|as ordered|as placed|lt\.? bestellung|laut bestellung", re.I)


def _numbers(text: str) -> set[float]:
    out: set[float] = set()
    for tok in re.findall(r"\d[\d.,]*\d|\d", text):
        for dec, thou in ((",", "."), (".", ",")):
            parts = tok.split(dec)
            if len(parts) > 2:
                continue
            whole = parts[0]
            if thou in whole and not re.fullmatch(r"\d{1,3}(\%s\d{3})+" % thou, whole):
                continue
            s = whole.replace(thou, "") + ("." + parts[1] if len(parts) == 2 else "")
            if re.fullmatch(r"\d+(\.\d+)?", s):
                out.add(round(float(s), 6))
    return out


def _dates(text: str) -> set[str]:
    out: set[str] = set()

    def add(y, m, d):
        try:
            out.add(dt.date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            pass

    for d, m, y in re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", text):
        add(y, m, d)
    for d, m, y in re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2})\b(?!\.?\d)", text):
        add(2000 + int(y), m, d)
    for d, m in re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(?!\d)", text):  # "19.02." without year
        if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
            out.add(f"--{int(m):02d}-{int(d):02d}")
    for y, m, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        add(y, m, d)
    for d, mon, y in re.findall(r"\b(\d{1,2})\.? ([A-Za-z]{3})[a-z]* (\d{4})\b", text):
        if mon.lower() in MONTHS:
            add(y, MONTHS[mon.lower()], d)
    return out


def _weeks(text: str) -> set[tuple[int, int | None]]:
    out = set()
    for w, y in re.findall(r"\b(?:KW|CW|week|Woche)\s*(\d{1,2})(?:\s*/\s*(\d{4}))?", text, re.I):
        out.add((int(w), int(y) if y else None))
    return out


def check(text: str, document_number: str, rows: list[dict]) -> list[str]:
    """Returns the values that are not in the document (empty list = all found)."""
    nums, dates, weeks = _numbers(text), _dates(text), _weeks(text)
    flat = re.sub(r"\s+", "", text).upper()
    missing = []

    def num(v, what):
        if v is not None and round(float(v), 6) not in nums:
            missing.append(f"{what} {v}")

    if document_number and re.sub(r"\s+", "", document_number).upper() not in flat:
        missing.append(f"document number {document_number}")
    for r in rows:
        where = f"item {r['poItemNo']}" if r.get("poItemNo") is not None else "extra line"
        part = re.sub(r"\s+", "", r.get("supplierPartNo") or "").upper()
        if part and part not in flat:
            missing.append(f"{where} part number {r['supplierPartNo']}")
        if r.get("rejected"):
            continue
        num(r.get("price"), f"{where} price")
        if float(r.get("priceUnit") or 1) != 1:
            num(r.get("priceUnit"), f"{where} price unit")
        if float(r.get("discountPct") or 0):
            num(r.get("discountPct"), f"{where} discount")
        if r.get("poItemNo") is not None:
            num(r.get("quantity"), f"{where} quantity")
        if r.get("date") and r["date"] not in dates and "--" + r["date"][5:] not in dates:
            missing.append(f"{where} date {r['date']}")
        if r.get("week"):
            m = re.fullmatch(r"(\d{4})-W(\d{2})", r["week"])
            if not m or not ({(int(m[2]), int(m[1])), (int(m[2]), None)} & weeks):
                missing.append(f"{where} week {r['week']}")
        if r.get("asOrdered") and not AS_ORDERED.search(text):
            missing.append(f"{where} 'as ordered'")
    return missing
