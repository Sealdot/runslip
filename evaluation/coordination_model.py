"""Compare human coordination minutes under configurable, synthetic RunSlip scenarios."""

import argparse
import json
import math
import random
from dataclasses import asdict, dataclass, replace


MANUAL_MINUTES = {
    "setup": 3.0, "plan": 0.6, "resource": 0.9, "review": 1.75,
    "handoff": 3.25, "recovery": 3.0, "extra_entry": 0.0,
}
RUNSLIP_MINUTES = {
    "setup": 12.0, "plan": 0.7, "resource": 0.35, "review": 0.75,
    "handoff": 1.0, "recovery": 1.25, "extra_entry": 0.25,
}


@dataclass(frozen=True)
class Scenario:
    tasks: int
    changes_rate: float
    handoff_rate: float
    recovery_rate: float
    unsigned_rate: float
    runslip_extra_entry: float = RUNSLIP_MINUTES["extra_entry"]


@dataclass(frozen=True)
class Milestone:
    attempts: int
    handoffs: int
    recoveries: int
    signed: bool


STANDARD = Scenario(12, 0.25, 0.30, 0.15, 0.10)
SCENARIOS = {
    "standard": STANDARD,
    "busy": Scenario(20, 0.45, 0.65, 0.35, 0.10),
    "small": Scenario(4, 0.05, 0.05, 0.05, 0.10),
    "slow-entry": replace(STANDARD, runslip_extra_entry=0.70),
}


def generate_batch(rng, scenario):
    milestones = []
    for _ in range(scenario.tasks):
        attempts = 1 + (rng.random() < scenario.changes_rate)
        handoffs = sum(rng.random() < scenario.handoff_rate for _ in range(attempts))
        recoveries = sum(rng.random() < scenario.recovery_rate for _ in range(attempts))
        milestones.append(Milestone(attempts, handoffs, recoveries, rng.random() >= scenario.unsigned_rate))
    return milestones


def count_actions(milestones, first_batch):
    attempts = sum(milestone.attempts for milestone in milestones)
    handoffs = sum(milestone.handoffs for milestone in milestones)
    recoveries = sum(milestone.recoveries for milestone in milestones)
    return {
        "setup": int(first_batch), "plan": len(milestones), "resource": attempts, "review": attempts,
        "handoff": handoffs, "recovery": recoveries,
        # One planning record, then start/acquire/release/submit/review on each attempt.
        "extra_entry": len(milestones) + 5 * attempts + handoffs + recoveries,
    }


def compare_batch(milestones, manual, runslip, first_batch):
    actions = count_actions(milestones, first_batch)
    manual_minutes = math.fsum(actions[key] * manual[key] for key in actions)
    runslip_minutes = math.fsum(actions[key] * runslip[key] for key in actions)
    saved = math.fsum(actions[key] * (manual[key] - runslip[key]) for key in actions)
    signed = sum(milestone.signed for milestone in milestones)
    return {
        "actions": actions, "signed_milestones": signed, "unsigned_milestones": len(milestones) - signed,
        "manual_minutes": manual_minutes, "runslip_minutes": runslip_minutes,
        "saved_minutes": saved, "saved_minutes_per_signed_milestone": saved / signed if signed else None,
    }


def simulate(scenario, seed, batches, manual, runslip):
    rng = random.Random(seed)
    paired = [
        compare_batch(generate_batch(rng, scenario), manual, runslip, first_batch=(index == 0))
        for index in range(batches)
    ]
    signed = sum(batch["signed_milestones"] for batch in paired)
    saved = math.fsum(batch["saved_minutes"] for batch in paired)
    extra_setup = runslip["setup"] - manual["setup"]
    recurring_saved = (saved + extra_setup) / batches
    if recurring_saved > 0:
        batches_to_break_even = max(1, math.ceil(extra_setup / recurring_saved))
    else:
        batches_to_break_even = 1 if recurring_saved >= extra_setup else None
    entries = sum(batch["actions"]["extra_entry"] for batch in paired)
    first = paired[0]
    return {
        "scenario": {**asdict(scenario), "runslip_extra_entry": runslip["extra_entry"]},
        "minutes_per_action": {"manual": manual, "runslip": runslip},
        "batches": paired,
        "summary": {
            "signed_milestones": signed,
            "unsigned_milestones": batches * scenario.tasks - signed,
            "mean_manual_minutes_per_batch": math.fsum(batch["manual_minutes"] for batch in paired) / batches,
            "mean_runslip_minutes_per_batch": math.fsum(batch["runslip_minutes"] for batch in paired) / batches,
            "mean_saved_minutes_per_batch": saved / batches,
            "saved_minutes_per_signed_milestone": saved / signed if signed else None,
            "mean_recurring_saved_minutes_per_batch": recurring_saved,
            "mean_workload_break_even_batches": batches_to_break_even,
            "break_even_runslip_entry_minutes_first_batch": (
                runslip["extra_entry"] + first["saved_minutes"] / first["actions"]["extra_entry"]
            ),
            "break_even_runslip_entry_minutes_recurring": (
                runslip["extra_entry"] + recurring_saved * batches / entries
            ),
        },
    }


def _positive_count(raw):
    value = int(raw)
    if value <= 0:
        raise argparse.ArgumentTypeError("expected a positive count")
    return value


def _rate(raw):
    value = float(raw)
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("expected a probability from 0 to 1")
    return value


def _cost(raw):
    action, separator, duration = raw.partition("=")
    if not separator or action not in MANUAL_MINUTES:
        raise argparse.ArgumentTypeError("expected ACTION=MINUTES where ACTION is " + ", ".join(MANUAL_MINUTES))
    try:
        minutes = float(duration)
    except ValueError:
        raise argparse.ArgumentTypeError("expected minutes as a number") from None
    if not math.isfinite(minutes) or minutes < 0:
        raise argparse.ArgumentTypeError("expected finite nonnegative minutes")
    return action, minutes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["all", *SCENARIOS], default="all")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batches", type=_positive_count, default=5)
    parser.add_argument("--tasks", type=_positive_count, help="milestones per batch")
    parser.add_argument("--changes-rate", type=_rate, help="probability of a second attempt per milestone")
    parser.add_argument("--handoff-rate", type=_rate, help="probability of a handoff per attempt")
    parser.add_argument("--recovery-rate", type=_rate, help="probability of a recovery per attempt")
    parser.add_argument("--unsigned-rate", type=_rate, help="probability of remaining unsigned at the cutoff")
    parser.add_argument("--manual", type=_cost, metavar="ACTION=MINUTES", action="append", default=[])
    parser.add_argument("--runslip", type=_cost, metavar="ACTION=MINUTES", action="append", default=[])
    args = parser.parse_args()

    result = {"evidence": "synthetic scenario", "seed": args.seed, "scenarios": {}}
    names = SCENARIOS if args.scenario == "all" else [args.scenario]
    scenario_overrides = {
        key: getattr(args, key) for key in ("tasks", "changes_rate", "handoff_rate", "recovery_rate", "unsigned_rate")
        if getattr(args, key) is not None
    }
    manual = {**MANUAL_MINUTES, **dict(args.manual)}
    for name in names:
        scenario = replace(SCENARIOS[name], **scenario_overrides)
        runslip = {**RUNSLIP_MINUTES, "extra_entry": scenario.runslip_extra_entry, **dict(args.runslip)}
        result["scenarios"][name] = simulate(scenario, args.seed, args.batches, manual, runslip)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
