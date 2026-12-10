import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

TERMS = ["running", "politics", "true crime", "startup"]
RAW = Path.home() / "podcast" / "py" / "raw"

run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
out_dir = RAW / run_id
out_dir.mkdir(parents=True, exist_ok=True)
problems = []
print("== fetch_all 시작", run_id, "==")

for term in TERMS:
    query = urllib.parse.urlencode({"term": term, "entity": "podcast", "limit": 10})
    url = "https://itunes.apple.com/search?" + query
    out = out_dir / (term.replace(" ", "-") + ".json")

    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            body = response.read()
    except OSError as error:
        problems.append(f"받기 실패: {term} ({error})")
        continue

    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(body)
    tmp.rename(out)

    try:
        found = json.loads(body)["resultCount"]
    except (ValueError, KeyError) as error:
        problems.append(f"응답이 이상함: {term} ({error})")
        continue

    print(f"  {term}: found {found} / {len(body)} bytes -> {out.name}")

if problems:
    print("== 불합격 ==")
    for problem in problems:
        print("-", problem)
    sys.exit(1)

print("== 합격 ==")
