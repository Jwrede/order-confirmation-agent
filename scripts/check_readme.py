"""Fails if the README tables between the results markers differ from `oca report`."""

import sys
from pathlib import Path

readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
start, end = "<!-- results:start -->\n", "<!-- results:end -->"
block = readme.split(start, 1)[1].split(end, 1)[0]
expected = Path(sys.argv[1]).read_text()
if block.strip() != expected.strip():
    sys.exit("README results block differs from `oca report`; update it")
print("README tables match results/summary.json")
