"""Measurement: every case through every configuration and model, against a fresh CAP service.

Phase 1 (record mode only): call claude -p for every case and prompt variant in parallel and store
the answers. Phase 2: replay the answers through the pipeline, one fresh ERP per model and
configuration, and compare the outcome with the expected one.
"""

from __future__ import annotations

import json
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import cases as cases_mod
from .agent import LLM, user_prompt
from .capserver import CapServer
from .odata import Client, quote
from .pipeline import CONFIGS, PO_NUMBER, process

ROOT = Path(__file__).resolve().parent.parent.parent
MODELS = ("haiku", "sonnet")


def record(model: str, cases: list[dict], workers: int, runs: int, effort: str | None = None, log=print):
    llm = LLM(model, mode="record", effort=effort)
    with CapServer() as cap:
        agent = Client("agent", base_url=cap.url)
        jobs = []
        for c in cases:
            po_id = PO_NUMBER.findall(c["text"])[0]
            po = agent.get(f"/PurchaseOrders({quote(po_id)})")
            items = agent.query("PurchaseOrderItems", filter=f"po_ID eq {quote(po_id)}", orderby="itemNo")
            for run in range(runs):
                for variant in ("anchored", "blind"):
                    jobs.append((variant, c["id"], user_prompt(variant, c["text"], po, items), run))

    def run(job):
        a = llm.ask(*job)
        log(f"{model} {job[0]:8} {job[1]} r{job[3]} {'ok' if a.output else 'ERROR ' + a.error} {a.duration_ms / 1000:.1f}s ${a.cost_usd:.4f}")

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(run, jobs))


def evaluate(model: str, config: str, cases: list[dict], run: int = 0, effort: str | None = None) -> list[dict]:
    llm = LLM(model, mode="replay", effort=effort)
    out = []
    with CapServer() as cap:
        agent = Client("agent", base_url=cap.url)
        for c in cases:
            r = process(c, config, llm, agent, run)
            r["set"] = c["set"]
            exp = c["expected"]
            r["expected_outcome"] = exp["outcome"]
            r["expected_deviations"] = exp["deviations"]
            r.pop("confirmation", None)
            out.append(r)
    return out


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    dev_cases = [r for r in rows if r["expected_outcome"] == "review"]
    clean = [r for r in rows if r["expected_outcome"] == "posted"]
    posted = [r for r in rows if r["outcome"] == "posted"]
    s = {
        "cases": n,
        "posted": len(posted),
        "correctly_posted": sum(r["expected_outcome"] == "posted" for r in posted),
        "false_posts": sum(r["outcome"] == "posted" for r in dev_cases),
        "with_deviation": len(dev_cases),
        "unnecessary_reviews": sum(r["outcome"] != "posted" for r in clean),
        "without_deviation": len(clean),
        "errors": sum(r["outcome"] == "error" for r in rows),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
        "median_s": round(statistics.median(r["duration_ms"] for r in rows) / 1000, 1),
    }
    if rows and rows[0]["config"] != "llm-verdict":
        s["exact_deviations"] = sum(r["outcome"] != "error" and r["deviations"] == r["expected_deviations"] for r in rows)
        kinds: dict[str, list[int]] = {}
        for r in rows:
            got = {tuple(d) for d in r["deviations"]}
            for d in r["expected_deviations"]:
                k = kinds.setdefault(d[1], [0, 0])
                k[1] += 1
                k[0] += tuple(d) in got
        s["found_by_kind"] = {k: v for k, v in sorted(kinds.items())}
    s["by_set"] = {}
    for name in sorted({r["set"] for r in rows}):
        part = [r for r in rows if r["set"] == name]
        s["by_set"][name] = {
            "false_posts": sum(r["outcome"] == "posted" and r["expected_outcome"] == "review" for r in part),
            "with_deviation": sum(r["expected_outcome"] == "review" for r in part),
            "unnecessary_reviews": sum(r["outcome"] != "posted" and r["expected_outcome"] == "posted" for r in part),
            "without_deviation": sum(r["expected_outcome"] == "posted" for r in part)}
    s["false_post_cases"] = [f"{r['case']} (run {r['run']})" for r in dev_cases if r["outcome"] == "posted"]
    s["unnecessary_review_cases"] = [f"{r['case']} (run {r['run']})" for r in clean if r["outcome"] != "posted"]
    return s


def run(out_dir: Path, models=MODELS, configs=tuple(CONFIGS), mode: str = "replay", workers: int = 4,
        runs: int = 3, effort: str | None = None, log=print) -> dict:
    cases = cases_mod.load()
    summary = {}
    for model in models:
        if mode == "record":
            record(model, cases, workers, runs, effort, log)
        for config in configs:
            rows = [r for k in range(runs) for r in evaluate(model, config, cases, k, effort)]
            d = out_dir / model
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{config}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
            summary.setdefault(model, {})[config] = summarize(rows)
            s = summary[model][config]
            log(f"{model:7} {config:18} posted {s['posted']:3}/{s['cases']}  false posts {s['false_posts']:2}/{s['with_deviation']}  "
                f"unnecessary reviews {s['unnecessary_reviews']:2}/{s['without_deviation']}")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    return summary
