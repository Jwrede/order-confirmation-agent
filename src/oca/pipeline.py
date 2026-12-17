"""One supplier order confirmation through the agent: find the order, read it from the ERP, let the
model transcribe the document, check the evidence, and create the confirmation in the ERP.

Configurations (what decides whether a confirmation is posted without a buyer):
  llm-verdict        model sees the full order and gives its own verdict; the verdict decides
                     (evaluated without writing to the ERP: this is the setup the ERP rules replace)
  anchored           model sees the full order; the ERP tolerance rules decide on its transcription
  anchored+evidence  as anchored, plus the evidence check
  blind              model sees only item numbers, part numbers, texts and units; ERP rules decide
  blind+evidence     as blind, plus the evidence check (the production setup of this repo)
"""

from __future__ import annotations

import datetime as dt
import json
import re

from . import evidence
from .agent import LLM, to_erp_lines, user_prompt
from .odata import Client, ODataError, quote

CONFIGS = {
    "llm-verdict": ("anchored", False, "llm"),
    "anchored": ("anchored", False, "erp"),
    "anchored+evidence": ("anchored", True, "erp"),
    "blind": ("blind", False, "erp"),
    "blind+evidence": ("blind", True, "erp"),
}
PO_NUMBER = re.compile(r"\b45\d{8}\b")


def _invalid(rows: list[dict]) -> list[str]:
    bad = []
    for r in rows:
        if r.get("date"):
            try:
                dt.date.fromisoformat(r["date"])
            except ValueError:
                bad.append(f"invalid date {r['date']}")
                r["date"] = None
        if r.get("week") and not re.fullmatch(r"\d{4}-W(0[1-9]|[1-4]\d|5[0-3])", r["week"]):
            bad.append(f"invalid week {r['week']}")
            r["week"] = None
    return bad


def process(case: dict, config: str, llm: LLM, agent: Client, run: int = 0) -> dict:
    variant, use_evidence, decider = CONFIGS[config]
    res = {"case": case["id"], "run": run, "config": config, "model": llm.model, "outcome": None, "deviations": [],
           "review_reason": "", "verdict": None, "cost_usd": 0.0, "duration_ms": 0, "error": ""}
    found = sorted(set(PO_NUMBER.findall(case["text"])))
    if len(found) != 1:
        res.update(outcome="review", review_reason=f"purchase order number not unique in document: {found}")
        return res
    po_id = found[0]
    try:
        po = agent.get(f"/PurchaseOrders({quote(po_id)})")
    except ODataError as e:
        res.update(outcome="review", review_reason=f"purchase order {po_id} not readable: {e}")
        return res
    items = agent.query("PurchaseOrderItems", filter=f"po_ID eq {quote(po_id)}", orderby="itemNo")
    ans = llm.ask(variant, case["id"], user_prompt(variant, case["text"], po, items), run)
    res.update(cost_usd=round(ans.cost_usd, 6), duration_ms=ans.duration_ms)
    if ans.output is None:
        res.update(outcome="review", review_reason=f"model error: {ans.error}", error=ans.error)
        return res
    out = ans.output
    rows = to_erp_lines(out)
    reasons = _invalid(rows)
    if use_evidence:
        missing = evidence.check(case["text"], out.get("document_number", ""), rows)
        if missing:
            reasons.append("not in document: " + "; ".join(missing))
    res["review_reason"] = " | ".join(reasons)[:500]
    if variant == "anchored":
        res["verdict"] = out.get("verdict")
    if decider == "llm":
        res["outcome"] = "posted" if out.get("verdict") == "match" and not reasons else "review"
        return res
    body = {"po_ID": po_id, "documentNumber": out.get("document_number") or f"unknown-{case['id']}",
            "reviewReason": res["review_reason"] or None, "lines": rows}
    try:
        conf = agent.post("/SupplierConfirmations", body)
    except ODataError as e:
        res.update(outcome="error", error=str(e)[:300])
        return res
    devs = json.loads(conf.get("deviations") or "[]")
    res.update(outcome=conf["status"], deviations=[[d["item"], d["kind"]] for d in devs], confirmation=conf["ID"])
    return res
