"""order-confirmation-agent command line.

  oca measure [--mode record|replay] [--model haiku] [--config blind+evidence] [--out results]
  oca report [--results results]           README tables from results/summary.json
  oca run CASE_ID [--config ...] [--model ...] [--url ...]   one case against a running CAP service
  oca review list|show ID|accept ID --note ..|reject ID --note .. [--user buyer]   the buyer's review queue
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import cases as cases_mod
from .agent import LLM
from .measure import MODELS, run
from .odata import Client, ODataError, quote
from .pipeline import CONFIGS, process
from .report import render

ROOT = Path(__file__).resolve().parent.parent.parent


def main(argv=None):
    ap = argparse.ArgumentParser(prog="oca")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--mode", choices=["replay", "record"], default="replay")
    m.add_argument("--model", action="append", choices=MODELS)
    m.add_argument("--config", action="append", choices=list(CONFIGS))
    m.add_argument("--out", default=str(ROOT / "results"))
    m.add_argument("--workers", type=int, default=4)
    m.add_argument("--effort")
    m.add_argument("--runs", type=int, default=3, help="runs per case (recordings r0..r{n-1})")
    r = sub.add_parser("report")
    r.add_argument("--results", default=str(ROOT / "results"))
    o = sub.add_parser("run")
    o.add_argument("case")
    o.add_argument("--config", default="blind+evidence", choices=list(CONFIGS))
    o.add_argument("--model", default="haiku")
    o.add_argument("--mode", choices=["replay", "record"], default="replay")
    o.add_argument("--url")
    o.add_argument("--run", type=int, default=0)
    v = sub.add_parser("review")
    v.add_argument("action", choices=["list", "show", "accept", "reject"])
    v.add_argument("id", nargs="?")
    v.add_argument("--note")
    v.add_argument("--url")
    v.add_argument("--user", default="buyer", help="ERP user (default buyer)")
    a = ap.parse_args(argv)

    if a.cmd == "measure":
        run(Path(a.out), models=a.model or MODELS, configs=a.config or tuple(CONFIGS), mode=a.mode,
            workers=a.workers, runs=a.runs, effort=a.effort)
    elif a.cmd == "report":
        print(render(json.loads((Path(a.results) / "summary.json").read_text())), end="")
    elif a.cmd == "run":
        case = next((c for c in cases_mod.load() if c["id"] == a.case), None)
        if not case:
            sys.exit(f"no case {a.case}")
        res = process(case, a.config, LLM(a.model, mode=a.mode), Client("agent", base_url=a.url), a.run)
        print(json.dumps(res, indent=1, ensure_ascii=False))
    elif a.cmd == "review":
        buyer = Client(a.user, base_url=a.url)
        try:
            if a.action == "list":
                for c in buyer.query("SupplierConfirmations", filter="status eq 'review'", orderby="createdAt"):
                    kinds = "; ".join(f"{d['item'] or '-'} {d['kind']}: {d['detail']}" for d in json.loads(c["deviations"] or "[]"))
                    print(f"{c['ID']}  PO {c['po_ID']}  {c['documentNumber']:16} {kinds or '-'}"
                          f"{'  agent: ' + c['reviewReason'] if c['reviewReason'] else ''}")
            elif a.action == "show":
                c = buyer.get(f"/SupplierConfirmations({quote(a.id)})", expand="lines")
                c["deviations"] = json.loads(c["deviations"] or "[]")
                print(json.dumps(c, indent=1, ensure_ascii=False))
            else:
                c = buyer.post(f"/SupplierConfirmations({quote(a.id)})/ConfirmationService.{a.action}", {"note": a.note})
                print(f"{c['ID']} {c['status']} by {c['decidedBy']}: {c['decisionNote']}")
        except ODataError as e:
            sys.exit(f"ERP: {e}")


if __name__ == "__main__":
    main()
