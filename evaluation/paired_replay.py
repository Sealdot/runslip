"""Offline control check against existing public results. No model calls."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adaptive
from evaluation import swe_replay


def evaluate(data):
    train, hold = swe_replay.split(next(iter(data.values())))
    training = {m: {k: rows[k] for group in train.values() for k in group} for m, rows in data.items()}
    control = min(training, key=lambda m: (-sum(x["resolved"] for x in training[m].values()),
                                           sum(x["cost"] for x in training[m].values()), m))
    choice = swe_replay.route(training, list(hold), 3)
    def samples(policy, label):
        rows = []
        for repo, cases in hold.items():
            for case in cases:
                point = data[policy[repo]][case]
                rows.append(dict(run=label + case, case=case, topic=repo, action="implement",
                                 ok=point["resolved"], cost=round(point["cost"] * 1000000)))
        return rows
    baseline = samples(dict.fromkeys(hold, control), "fixed-")
    option = samples(choice, "dynamic-")
    return dict(cohort="historical_replay", control=control, cost_unit="source cost * 1000000",
                fixed_solved=sum(x["ok"] for x in baseline), dynamic_solved=sum(x["ok"] for x in option),
                check=adaptive.comparison(baseline, option, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    print(json.dumps(evaluate(swe_replay.load(parser.parse_args().cache, False)), indent=2))
