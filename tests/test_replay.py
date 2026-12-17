"""The committed recordings replay through the pipeline to the committed results."""

import json
from pathlib import Path

from oca import cases
from oca.measure import evaluate

ROOT = Path(__file__).resolve().parent.parent


def test_blind_evidence_replay_matches_committed_results(cap):
    rows = evaluate("haiku", "blind+evidence", cases.load(), run=0)
    committed = [json.loads(x) for x in (ROOT / "results" / "haiku" / "blind+evidence.jsonl").read_text().splitlines()]
    committed = [r for r in committed if r["run"] == 0]
    assert rows == committed
