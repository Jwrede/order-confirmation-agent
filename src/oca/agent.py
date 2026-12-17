"""The LLM step: one supplier order confirmation -> structured lines via claude -p.

Two prompt variants:
- "anchored": the model sees the full purchase order from the ERP (quantities, prices, dates) and is
  also asked for its own verdict (match or deviation) under the buyer's tolerance rules.
- "blind": the model sees only the order items' numbers, part numbers, texts and units, so it can
  map lines to items but cannot copy ordered quantities, prices or dates.

Live calls go through `claude -p` (no tools, JSON schema output). Every answer is recorded under
recordings/<model>/<variant>/<case>.json (run 0) or <case>.r<n>.json (repeated runs); replay reads the recording and refuses it if the prompt,
schema, model or effort changed.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RECORDINGS = ROOT / "recordings"

TRANSCRIBE = """You read order confirmations (German: Auftragsbestaetigung) that suppliers send for a
purchase order of our company, and transcribe what the supplier confirms into structured data.
Transcribe the values the supplier states. Do not correct them towards the order and do not
calculate anything. Rules:
- lines: one entry per order item or extra charge the supplier mentions. po_item is our item number
  (10, 20, ...) the line refers to; null for lines that are not on our order (freight, surcharges).
- supplier_part_no: the supplier's article number as written for that line ("" if none is given).
- unit: UN/ECE Recommendation 20 code (PCE pieces, MTR metres, KGM kilograms).
- price: the price as printed (null if none is given); price_unit: the quantity that price refers
  to (1, or e.g. 100 for "per 100"); discount_percent: as printed, else 0. For a charge line the
  price is the charge amount, quantity 1.
- schedule: one entry per confirmed delivery: quantity; date as YYYY-MM-DD if a date is given; week
  as YYYY-Www (ISO week, e.g. 2027-W07) if only a calendar week is given; as_ordered true if the
  supplier only says the delivery date is as ordered or as requested.
- status "rejected" (with an empty schedule) if the supplier cannot deliver the item, else "confirmed".
- If the supplier confirms the order as placed, or writes that all other lines are as ordered,
  those lines are confirmed with the values of the order as quoted in the message.
- document_number: the supplier's order confirmation number."""

VERDICT = """
Also decide whether the confirmation agrees with our purchase order (shown below the message) within
our tolerances: net price per unit (after discount, per one unit) at most 1 % from the order price;
exactly the ordered quantity; every delivery not after the requested date and at most 5 days before
it (a week-only confirmation counts as the Friday of that week); same article number and unit; no
lines that are not on the order; every order item confirmed. verdict "match" if all of this holds,
else "deviation", and list the deviations briefly."""

SYSTEM = {"anchored": TRANSCRIBE + "\n" + VERDICT, "blind": TRANSCRIBE}

_LINE = {
    "type": "object",
    "properties": {
        "po_item": {"type": ["integer", "null"]},
        "supplier_part_no": {"type": "string"},
        "description": {"type": "string"},
        "unit": {"type": "string"},
        "price": {"type": ["number", "null"]},
        "price_unit": {"type": "number"},
        "discount_percent": {"type": "number"},
        "status": {"type": "string", "enum": ["confirmed", "rejected"]},
        "schedule": {"type": "array", "items": {"type": "object", "properties": {
            "quantity": {"type": "number"},
            "date": {"type": ["string", "null"]},
            "week": {"type": ["string", "null"]},
            "as_ordered": {"type": "boolean"}},
            "required": ["quantity", "date", "week", "as_ordered"]}},
    },
    "required": ["po_item", "supplier_part_no", "description", "unit", "price", "price_unit", "discount_percent",
                 "status", "schedule"],
}
_BASE = {"document_number": {"type": "string"}, "lines": {"type": "array", "items": _LINE}}
SCHEMA = {
    "blind": {"type": "object", "properties": _BASE, "required": ["document_number", "lines"]},
    "anchored": {"type": "object", "properties": {
        **_BASE, "verdict": {"type": "string", "enum": ["match", "deviation"]},
        "deviations": {"type": "array", "items": {"type": "string"}}},
        "required": ["document_number", "lines", "verdict", "deviations"]},
}


def user_prompt(variant: str, text: str, po: dict, items: list[dict]) -> str:
    if variant == "anchored":
        view = [{"item": i["itemNo"], "supplier_part_no": i["supplierPartNo"], "description": i["description"],
                 "unit": i["unit"], "quantity": float(i["quantity"]), "net_price_per_unit": float(i["netPrice"]),
                 "requested_delivery": i["deliveryDate"]} for i in items]
    else:
        view = [{"item": i["itemNo"], "supplier_part_no": i["supplierPartNo"], "description": i["description"],
                 "unit": i["unit"]} for i in items]
    return (f"<message>\n{text}</message>\n\n"
            f"Our purchase order {po['ID']} in the ERP (supplier {po['supplier_ID']}):\n"
            f"{json.dumps(view, ensure_ascii=False, indent=1)}\n")


def recording_key(variant: str, model: str, effort: str | None, prompt: str) -> str:
    h = hashlib.sha256()
    for part in (SYSTEM[variant], json.dumps(SCHEMA[variant], sort_keys=True), model, str(effort), prompt):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()[:16]


class LLMError(Exception):
    pass


@dataclass
class Answer:
    output: dict | None
    cost_usd: float
    duration_ms: int
    error: str = ""


class LLM:
    """mode "replay": recordings only. mode "record": call claude -p when no matching recording exists."""

    def __init__(self, model: str, mode: str = "replay", effort: str | None = None, recordings: Path = RECORDINGS,
                 timeout: int = 240):
        self.model, self.mode, self.effort, self.timeout = model, mode, effort, timeout
        self.dir = Path(recordings) / model

    def ask(self, variant: str, case: str, prompt: str, run: int = 0) -> Answer:
        path = self.dir / variant / (f"{case}.json" if run == 0 else f"{case}.r{run}.json")
        key = recording_key(variant, self.model, self.effort, prompt)
        if path.exists():
            rec = json.loads(path.read_text())
            if rec.get("key") == key:
                return Answer(rec["output"], rec["cost_usd"] or 0.0, rec["duration_ms"] or 0, rec.get("error", ""))
            if self.mode == "replay":
                raise LLMError(f"recording {path} is for another prompt, schema, model or effort; record again")
        elif self.mode == "replay":
            raise LLMError(f"no recording {path}; run with --mode record")
        rec = self._call(variant, prompt)
        rec.update(key=key, case=case, variant=variant, run=run)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        return Answer(rec["output"], rec["cost_usd"] or 0.0, rec["duration_ms"] or 0, rec.get("error", ""))

    def _call(self, variant: str, prompt: str) -> dict:
        cmd = ["claude", "-p", "--model", self.model, "--tools", "", "--strict-mcp-config", "--mcp-config",
               '{"mcpServers":{}}', "--setting-sources", "", "--no-session-persistence",
               "--system-prompt", SYSTEM[variant], "--output-format", "json",
               "--json-schema", json.dumps(SCHEMA[variant]), "--max-budget-usd", "0.50"]
        if self.effort:
            cmd += ["--effort", self.effort]
        rec = {"model": self.model, "effort": self.effort, "prompt": prompt, "output": None, "cost_usd": None,
               "duration_ms": None}
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="oca-") as tmp:
            try:
                p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout, cwd=tmp)
            except subprocess.TimeoutExpired:
                rec.update(error=f"timeout after {self.timeout}s", duration_ms=int((time.monotonic() - t0) * 1000))
                return rec
        try:
            out = json.loads(p.stdout)
        except json.JSONDecodeError:
            rec.update(error=(p.stderr or p.stdout)[:300], duration_ms=int((time.monotonic() - t0) * 1000))
            return rec
        rec.update(cost_usd=out.get("total_cost_usd"), duration_ms=out.get("duration_ms"),
                   resolved_models=sorted((out.get("modelUsage") or {}).keys()))
        if out.get("is_error") or out.get("structured_output") is None:
            rec["error"] = str(out.get("result") or out.get("subtype"))[:300]
        else:
            rec["output"] = out["structured_output"]
        return rec


def to_erp_lines(output: dict) -> list[dict]:
    """Model output -> SupplierConfirmationLines rows (one row per schedule entry)."""
    rows = []
    for ln in output.get("lines") or []:
        base = {"poItemNo": ln.get("po_item"), "supplierPartNo": (ln.get("supplier_part_no") or "").strip(),
                "description": (ln.get("description") or "")[:200], "unit": (ln.get("unit") or "").strip().upper(),
                "price": ln.get("price"), "priceUnit": ln.get("price_unit") or 1,
                "discountPct": ln.get("discount_percent") or 0, "asOrdered": False, "rejected": False}
        if ln.get("status") == "rejected":
            rows.append({**base, "quantity": 0, "date": None, "week": None, "rejected": True})
            continue
        sched = ln.get("schedule") or []
        if ln.get("po_item") is None and not sched:
            sched = [{"quantity": 1, "date": None, "week": None, "as_ordered": False}]
        for s in sched:
            rows.append({**base, "quantity": s.get("quantity") or 0, "date": s.get("date") or None,
                         "week": s.get("week") or None, "asOrdered": bool(s.get("as_ordered"))})
    return rows
