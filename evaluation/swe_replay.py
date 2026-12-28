"""Historical policy replay. Download only explicitly requested, pinned public score files."""
import argparse
import hashlib
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import assignment
from capabilities import read_json, utc
from runqueue import require

COMMIT = "40f164d5b8f1d249bf95a6df8b74b577fd8e519d"
BASE = f"https://raw.githubusercontent.com/SWE-bench/experiments/{COMMIT}/evaluation/verified"
DAY = "20260217_mini-v2.0.0_"
AT = "2026-02-17T12:00:00Z"


def load(cache, fetch):
    rows = {}
    for name, expected in read_json(HERE / "swe_files.json").items():
        path = cache / (name + ".json")
        if not path.is_file() and fetch:
            cache.mkdir(parents=True, exist_ok=True)
            with urlopen(f"{BASE}/{name}/per_instance_details.json", timeout=30) as response:
                blob = response.read(200000)
            require(hashlib.sha256(blob).hexdigest() == expected, f"Unexpected download: {name}")
            with path.open("xb") as stream:
                stream.write(blob)
        blob = path.read_bytes()
        require(hashlib.sha256(blob).hexdigest() == expected and name.startswith(DAY), f"Wrong input: {name}")
        data = json.loads(blob)
        require(len(data) == 500 and all(type(v["resolved"]) is bool and math.isfinite(v["cost"])
                                       and v["cost"] >= 0 for v in data.values()), "Check scores and costs.")
        rows[name[len(DAY):]] = data
    require(len(rows) == 11 and len(set.intersection(*(set(x) for x in rows.values()))) == 500,
            "Expected 11 complete, paired sets.")
    return rows


def split(ids, fold=None):
    groups = defaultdict(list)
    for case in ids:
        groups[case.rsplit("-", 1)[0]].append(case)
    train, holdout = {}, {}
    for repo in sorted(groups):
        cases = sorted(groups[repo], key=lambda k: hashlib.sha256(k.encode()).digest())
        if fold is None:
            n = 7 * len(cases) // 10
            train[repo], holdout[repo] = cases[:n], cases[n:]
        else:
            train[repo] = [c for i, c in enumerate(cases) if i % 5 != fold]
            if cases[fold::5]:
                holdout[repo] = cases[fold::5]
    return train, holdout


def route(training, topics, tolerance):
    """No holdout labels, costs or case IDs reach the planner."""
    snap = read_json(HERE.parent / "examples/writing-inventory.json")
    end = "2026-02-17T12:05:00Z"
    for ep in snap["endpoints"]:
        ep.update(observed_at=AT, expires_at=end)
    ep = snap["endpoints"][1]
    ep.update(endpoint_id="mini-swe")
    ep["facts"]["actions"]["value"] = ["implement"]
    ep["facts"]["models"] = dict(value={m: [] for m in training}, state="verified", source="fixture")
    worker = dict(ready=True, observed_at=AT, expires_at=end, allow={}, blocked={},
                  proof={k: "benchmark only" for k in ("implement", "read", "write")})
    tasks = []
    for i, topic in enumerate(topics):
        task = "repo-" + str(i)
        worker["allow"][task] = "historical replay"
        tasks.append(dict(id=task, action="implement", state="open", work="Resolve a held-out issue",
                          why="Historical code repair", read=[task], write=[task], resources=[],
                          accept=["Official tests pass."]))
    base = dict(version=1, project="public-replay", revision="mini-2", goal="Resolve issues")
    plan = dict(base, lead="codex-cli", reviewer="reviewer", workers={"mini-swe": worker}, tasks=tasks)
    history = []
    for model, cases in training.items():
        for case, item in cases.items():
            history.append(dict(worker="mini-swe", model=model, version=model, action="implement",
                                topic=case.rsplit("-", 1)[0], ok=item["resolved"], at=AT,
                                run="s-" + hashlib.sha256((model + "/" + case).encode()).hexdigest(),
                                evidence=case, cost=round(item["cost"] * 1000000)))
    catalog = {m: dict(version=m, proof=DAY + m, modes=["fresh"], tasks=list(worker["allow"])) for m in training}
    policy = dict(base, history=history, tolerance_pp=tolerance, max_parallel=16,
                  tasks={t["id"]: dict(topic=k) for t, k in zip(tasks, topics)},
                  workers={"mini-swe": dict(slots=16, models=catalog)})
    report = assignment.assess(plan, snap, utc(AT), adaptive=policy)
    return {topic: row["allocation"]["model"] for topic, row in zip(topics, report["tasks"])}


def evaluate(rows, fold=None):
    train, hold = split(next(iter(rows.values())), fold)
    fit = {m: {k: items[k] for ids in train.values() for k in ids} for m, items in rows.items()}
    score = lambda d: sum(v["resolved"] for v in d.values())
    cost = lambda d: math.fsum(v["cost"] for v in d.values())
    best = min(fit, key=lambda m: (-score(fit[m]), cost(fit[m]), m))
    cheap = min(fit, key=lambda m: (cost(fit[m]), m))
    # Supplementary control. Apply the same 3 pp tolerance once, without per-repository routing.
    close = [m for m in fit if (score(fit[best]) - score(fit[m])) * 100 <= 3 * len(fit[best])]
    affordable = min(close, key=lambda m: (cost(fit[m]), m))
    selected = {k: route(fit, list(hold), k) for k in (0, 3)}
    n = sum(map(len, hold.values()))
    def stats(choices, paired_interval=False):
        points, refs, wins, loss, paired = [], [], 0, 0, []
        for repo, cases in hold.items():
            delta = 0
            for case in cases:
                ref, actual = rows[best][case], rows[choices[repo]][case]
                refs.append(ref["cost"])
                points.append(actual)
                difference = int(actual["resolved"]) - int(ref["resolved"])
                wins += difference > 0
                loss += difference < 0
                delta += difference
            paired.append((len(cases), delta))
        out = dict(solved=sum(p["resolved"] for p in points), cost=round(math.fsum(p["cost"] for p in points), 4))
        if paired_interval:
            rng = random.Random(42)
            draws = []
            for _ in range(5000):
                sample = rng.choices(paired, k=len(paired))
                draws.append(round(100 * sum(d for _, d in sample) / sum(k for k, _ in sample), 2))
            draws.sort()
            out.update(wins=wins, losses=loss, change_pp=round(100 * (wins-loss) / n, 2),
                       saving_pct=round(100 * (1 - out["cost"] / math.fsum(refs)), 2),
                       bootstrap_repo_pp=[draws[125], draws[4874]])
        return out
    return dict(source=BASE, cohort=DAY, train=len(fit[best]), held_out=n, repositories=len(hold),
                best_training=best, cheapest_training=cheap, cheapest_within_3pp_training=affordable,
                training={m: dict(solved=score(fit[m]), cost=round(cost(fit[m]), 4)) for m in fit},
                policies={str(k):dict(stats(v, fold is None), by_repo=v) for k, v in selected.items()},
                fixed={m: stats(dict.fromkeys(hold, m)) for m in rows})


def sensitivity(rows):
    """Secondary analysis. Each issue is scored once, using only the other four folds to choose."""
    folds = []
    for i in range(5):
        data = evaluate(rows, fold=i)
        output = {f"adaptive_{k}": dict(solved=v["solved"], cost=v["cost"]) for k, v in data["policies"].items()}
        for name in ("best_training", "cheapest_within_3pp_training", "cheapest_training"):
            model = data[name]
            output[name] = dict(model=model, **data["fixed"][model])
        folds.append(dict(n=data["held_out"], results=output))
    totals = {name: dict(solved=sum(f["results"][name]["solved"] for f in folds),
                         cost=round(math.fsum(f["results"][name]["cost"] for f in folds), 4))
              for name in folds[0]["results"]}
    return dict(folds=folds, totals=totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--fetch", action="store_true", help="fetch missing public data, checking all file hashes")
    args = parser.parse_args()
    rows = load(args.cache, args.fetch)
    print(json.dumps(dict(evaluate(rows), supplementary_5fold=sensitivity(rows)), indent=2))
