"""Inspect two public evaluation sources. Print aggregate metadata without saving records."""

import csv
import json
import sys
import urllib.parse
import urllib.request
import zlib
from collections import Counter


AIDEV_SNAPSHOT = "b8dc67df93e7c11f6f20c84129db7232eb1ec253"
BORG_GENERATION = "1416266797421000"
BORG_OBJECT = "https://storage.googleapis.com/clusterdata-2011-2/task_events/part-00001-of-00500.csv.gz"


def viewer_page(config):
    query = urllib.parse.urlencode({
        "dataset": "hao-li/AIDev", "config": config, "split": "train", "offset": 0, "length": 100
    })
    request = urllib.request.Request("https://datasets-server.huggingface.co/rows?" + query,
                                     headers={"User-Agent": "RunSlip-evaluation"})
    with urllib.request.urlopen(request, timeout=25) as response:
        data = json.load(response)
        revision = response.headers.get("X-Revision")
    if not revision:
        raise ValueError("AIDev viewer did not identify the source revision")
    return revision, [item["row"] for item in data["rows"]], [field["name"] for field in data["features"]]


def review_sample():
    revision, reviews, fields = viewer_page("pr_reviews")
    commits_revision, commits, _ = viewer_page("pr_commits")
    if revision != commits_revision:
        raise ValueError("The two AIDev pages have different revisions. Retry on a consistent snapshot.")
    return {
        "revision": revision,
        "matches_documented_snapshot": revision == AIDEV_SNAPSHOT,
        "reviews_read": len(reviews),
        "states": dict(Counter(row["state"] for row in reviews)),
        "review_has_commit_id_column": "commit_id" in fields,
        "commits_read": len(commits),
        "commits_with_sha": sum(bool(row.get("sha")) for row in commits),
    }


def resource_sample():
    request = urllib.request.Request(BORG_OBJECT + "?generation=" + BORG_GENERATION, headers={
        "Range": "bytes=0-131071", "User-Agent": "RunSlip-evaluation"
    })
    with urllib.request.urlopen(request, timeout=25) as response:
        if response.status != 206:
            raise ValueError("The pinned Google trace did not return the requested byte range")
        compressed = response.read(131072)
    # Decode only the initial gzip block. Keep whole CSV lines from the bounded response.
    prefix = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(compressed).decode("ascii")
    complete_lines = prefix.rsplit("\n", 1)[0].splitlines()[:500]
    rows = list(csv.reader(complete_lines))
    if len(rows) != 500 or any(len(row) != 13 for row in rows):
        raise ValueError("Unexpected Google task_events sample size or column count")
    return {
        "generation": BORG_GENERATION,
        "task_events_read": len(rows),
        "columns": len(rows[0]),
        "event_type_counts": dict(Counter(row[5] for row in rows)),
        "timestamp_range_us": [int(rows[0][0]), int(rows[-1][0])],
    }


def main():
    try:
        result = {"aidev": review_sample(), "google_cluster": resource_sample()}
    except (OSError, ValueError, KeyError, zlib.error) as error:
        print(f"Public data probe failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
