#!/usr/bin/env bash
# One clean and one deviating order confirmation through the agent (replayed model answers), the
# buyer's review queue, and the buyer's decision. Needs `npm ci` in cap/ and `pip install -e .`.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=${PORT:-4791}
URL="http://127.0.0.1:$PORT/odata/v4/confirmation"
(cd cap && PORT=$PORT exec node_modules/.bin/cds-serve >/tmp/oca-example-cap.log 2>&1) &
CAP=$!
trap 'kill $CAP 2>/dev/null || true' EXIT
for _ in $(seq 1 100); do curl -s -o /dev/null "$URL/\$metadata" && break; sleep 0.2; done

echo "== C001: confirmation without deviation"
oca run C001 --url "$URL" | python3 -c "import json,sys; r=json.load(sys.stdin); print(r['outcome'], r['deviations'])"
echo "== C004: supplier moves item 20 by one working day"
sed -n '10,14p' <(python3 -c "import json; print(next(json.loads(l) for l in open('data/cases.jsonl') if '\"C004\"' in l)['text'])")
oca run C004 --url "$URL" | python3 -c "import json,sys; r=json.load(sys.stdin); print(r['outcome'], r['deviations'])"
echo "== buyer's review queue"
oca review list --url "$URL"
ID=$(oca review list --url "$URL" | head -1 | cut -d' ' -f1)
echo "== the agent may not decide it"
oca review accept "$ID" --note "agent tries" --user agent --url "$URL" || true
echo "== the buyer accepts it"
oca review accept "$ID" --note "one day later is fine for production" --url "$URL"
