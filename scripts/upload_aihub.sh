#!/usr/bin/env bash
set -euo pipefail
bundle=${1:?Bundle path required}
response=${2:?Response path required}
: "${AIHUB_ACCESS_KEY:?Configure AIHUB_ACCESS_KEY secret}"
: "${AIHUB_SECRET_KEY:?Configure AIHUB_SECRET_KEY secret}"
[[ -s "$bundle" ]]
# No retries: a timed-out POST may already have committed the import.
if ! status=$(curl --silent --show-error --connect-timeout 30 --max-time 300 \
    --output "$response" --write-out '%{http_code}' \
    -H "X-Access-Key: $AIHUB_ACCESS_KEY" \
    -H "X-Secret-Key: $AIHUB_SECRET_KEY" \
    -F "files=@$bundle" \
    https://aibenchmarkinghub.intel.com/api/results/import); then
    echo '::error::AIHub request failed; check AIHub before retrying.'
    exit 1
fi
if [[ "$status" != 200 ]]; then
    echo "::error::AIHub import returned HTTP $status; inspect response artifact before retrying."
    exit 1
fi
python3 - "$response" <<'PYCODE'
import json, os, sys
from urllib.parse import urljoin, urlsplit
body = json.load(open(sys.argv[1]))
# Find bundle results without assuming a particular outer response envelope.
def walk(obj):
    if isinstance(obj, dict):
        if 'benchmark_url' in obj and 'successful' in obj and 'failed' in obj:
            yield obj
        for value in obj.values():
            yield from walk(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from walk(value)
rows = list(walk(body))
if len(rows) != 1 or rows[0]['failed'] != 0 or rows[0]['successful'] <= 0:
    sys.exit('Unexpected AIHub response; inspect response artifact before retrying.')
r = rows[0]
url = urljoin('https://aibenchmarkinghub.intel.com/', r['benchmark_url'])
parts = urlsplit(url)
if parts.scheme != 'https' or parts.netloc != 'aibenchmarkinghub.intel.com':
    sys.exit('Unexpected benchmark URL; inspect response artifact.')
with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
    f.write(f"\n## AIHub import\n\nImported {r['successful']} runs.\n\n{url}\n")
print(f"AIHub imported {r['successful']} runs.")
PYCODE
