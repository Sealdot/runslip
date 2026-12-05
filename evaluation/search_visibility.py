"""Sample the five pre-registered GitHub repository searches at default relevance."""

import json
import subprocess
from datetime import datetime, timezone

REPO = "Sealdot/runslip"
QUERIES = (
    "runslip in:name",
    "codex simulator queue in:name,description,readme",
    "codex independent review in:name,description",
    "topic:workflow-orchestration topic:codex",
    "模拟器 签收 in:readme",
)


def sample():
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    for query in QUERIES:
        cmd = ["gh", "api", "-X", "GET", "search/repositories", "-f", "q=" + query, "-f", "per_page=10"]
        response = subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=45)
        row = {"query": query, "rank_in_top_ten": None}
        if response.returncode == 0:
            data = json.loads(response.stdout)
            names = [item["full_name"] if not item["private"] else "(private)" for item in data["items"]]
            row.update(top_ten=names, total=data["total_count"], incomplete=data["incomplete_results"],
                       rank_in_top_ten=names.index(REPO) + 1 if REPO in names else None)
        else:
            row["error"] = "GitHub search request failed"
        rows.append(row)
    return dict(observed_utc=stamp, engine="GitHub REST search/repositories", order="best match", queries=rows)


if __name__ == "__main__":
    print(json.dumps(sample(), indent=2, ensure_ascii=False))
