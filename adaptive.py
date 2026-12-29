"""Opt-in model and session policy. No agents, network, queue mutations or inherited grants."""
from collections import defaultdict
from datetime import timedelta

from capabilities import digest, effective, identifier, keys, natural, read_json, strings, utc
from handoff import text
from runqueue import require

MODES = ("fresh", "continue", "fork", "restart")
FIELDS = ("worker", "model", "version", "action")
METRICS = ("cost", "seconds", "rework")


def mean(rows, metric):
    # Never reward absent measurements as zero.
    if rows and all(metric in r for r in rows):
        return sum(r[metric] for r in rows) // len(rows)


def profile(rows, topic):
    """Shrink sparse topic evidence toward the same version's action baseline."""
    specific = [r for r in rows if r["topic"] == topic]
    n = len(rows)
    summary = dict(samples=n, similar=len(specific), quality_bp=None)
    if n < 3:
        return summary
    success = sum(r["ok"] for r in rows)
    if len(specific) >= 3:
        m = len(specific)
        quality = (sum(r["ok"] for r in specific) * n + 20 * success) * 10000 // (n * (m + 20))
        pool = specific
    else:
        quality, pool = success * 10000 // n, rows
    summary.update(quality_bp=quality, **{k: mean(pool, k) for k in METRICS})
    return summary


def rank(options, tolerance):
    """Return qualified alternatives, best first. Unknowns never win on assumed cost."""
    measured = [x for x in options if x["profile"]["quality_bp"] is not None]
    best = max((x["profile"]["quality_bp"] for x in measured), default=0)
    close = [x for x in measured if x["profile"]["quality_bp"] >= best - tolerance * 100]
    compare_cost = tolerance and all(x["profile"]["cost"] is not None for x in close)
    def order(x):
        p = x["profile"]
        q = p["quality_bp"]
        good = q is not None and q >= best - tolerance * 100
        unknown = 10**17
        return (q is None, not good, p["cost"] if good and compare_cost else 0,
                -q if q is not None else 0, -len(x["preferred"]),
                *(p[k] if p.get(k) is not None else unknown for k in ("rework", "cost", "seconds")),
                x["worker"], x["model"])
    return sorted(options, key=order)


def observations(history, now, window):
    from assignment import ROLES
    require(isinstance(history, list), "Supply outcome records as a list.")
    unique = {}
    for item in history:
        keys(item, (*FIELDS, "topic", "run", "at", "ok", "evidence"), (*METRICS, "mode", "parallel", "case"))
        require(all(identifier(item[k]) for k in (*FIELDS, "topic", "run"))
                and item["action"] in ROLES and type(item["ok"]) is bool and text(item["evidence"])
                and all(natural(item[k]) for k in METRICS if k in item)
                and ("case" not in item or identifier(item["case"]))
                and item.get("mode", "fresh") in MODES and type(item.get("parallel", False)) is bool,
                "Invalid observation. Use a reviewed run, model version, topic and outcome.")
        require(item["run"] not in unique or unique[item["run"]] == item, "Conflicting result for the same run.")
        unique[item["run"]] = item
    return [r for r in unique.values() if now - timedelta(days=window) <= utc(r["at"]) <= now]


def choose_session(spec, modes, rows, last, action):
    """A new window and a smaller payload are different decisions."""
    session = spec.get("session")
    intent = spec.get("intent", "independent")
    pinned = spec.get("pin")
    signals = set(spec.get("signals", []))
    reasons = []
    if action == "audit" and intent != "followup" and pinned in ("continue", "fork"):
        return None
    if action == "audit" and intent != "followup":
        intent = "independent"
    if "scope_changed" in signals or "goal_changed" in signals:
        mode = "restart"
        reasons.append("boundary_changed")
    elif last and last.get("changed") and (pinned in ("continue", "fork") or
                                              not pinned and intent != "independent"):
        mode = "restart"
        reasons.append("model_or_goal_changed")
    elif pinned:
        mode = pinned
        reasons.append("explicit_choice")
    elif "stalled" in signals or "drift" in signals:
        mode = "restart"
        reasons.append("stalled_or_drift")
    elif not session or intent == "independent":
        mode = "fresh"
        reasons.append("independent" if intent == "independent" else "no_session")
    elif not last or not last["usable"]:
        mode = "restart"
        reasons.append("unverified_history")
    elif intent == "explore":
        mode = "fork" if "fork" in modes else "fresh"
        reasons.append("alternative")
    else:
        mode = "continue"
        reasons.append("same_goal")
        # Only compare like-for-like outcomes. Context pressure alone isn't a failure.
        matching = [r for r in rows if r["topic"] == spec["topic"]]
        resume = [r["ok"] for r in matching if r.get("mode") == "continue"]
        clean = [r["ok"] for r in matching if r.get("mode") in ("fresh", "restart")]
        if (len(resume) >= 3 and len(clean) >= 3 and
                sum(clean) / len(clean) - sum(resume) / len(resume) >= .2):
            mode = "restart"
            reasons.append("continuation_underperformed")
        elif "noisy" in signals and len(resume) < 3:
            mode = "restart"
            reasons.append("noisy_unproven")
    if pinned and mode != pinned:
        return None
    if mode in ("continue", "fork") and (not last or not last["usable"] or mode not in modes):
        if pinned:
            return None
        mode = "restart"
        reasons.append("cannot_inherit")
    return dict(mode=mode, parent=session if mode in ("continue", "fork") else None, reasons=reasons)


def load(args):
    name = getattr(args, "adaptive", None)
    if name is None:
        return None
    config = read_json(name)
    require(isinstance(config, dict), "Supply an adaptive policy object.")
    return config


class Policy:
    def __init__(self, config, plan, now, knowledge=None):
        import context_feedback
        import context_store
        keys(config, ("version", "project", "revision", "goal", "workers", "tasks"),
             ("history", "max_parallel", "tolerance_pp", "window_days"))
        require(type(config["version"]) is int and config["version"] == 1
                and all(config[k] == plan[k] for k in ("project", "revision", "goal")),
                "Recheck the policy against the current project, revision and goal.")
        self.config, self.now, self.plan = config, now, plan
        self.limit = config.get("max_parallel", 3)
        self.tolerance = config.get("tolerance_pp", 0)
        days = config.get("window_days", 90)
        require(natural(self.limit) and 1 <= self.limit <= 32 and natural(self.tolerance)
                and self.tolerance <= 100 and natural(days) and 1 <= days <= 3650, "Invalid policy bounds.")
        self.workers = config["workers"]
        self.tasks = config["tasks"]
        jobs = {t["id"]: t for t in plan["tasks"]}
        require(isinstance(self.workers, dict) and self.workers.keys() <= plan["workers"].keys()
                and isinstance(self.tasks, dict) and self.tasks.keys() <= jobs.keys(), "Unknown worker or task.")
        for name, spec in self.workers.items():
            keys(spec, ("slots", "models"))
            require(natural(spec["slots"]) and 1 <= spec["slots"] <= 16 and
                    isinstance(spec["models"], dict) and spec["models"], "Verify capacity and models.")
            for model, entry in spec["models"].items():
                keys(entry, ("version", "proof", "modes", "tasks"), ("observed_at",))
                if "observed_at" in entry:
                    utc(entry["observed_at"])
                require(identifier(model) and identifier(entry["version"]) and text(entry["proof"])
                        and strings(entry["modes"]) and "fresh" in entry["modes"]
                        and set(entry["modes"]) <= set(MODES) and strings(entry["tasks"])
                        and set(entry["tasks"]) <= jobs.keys(), "Check model/version, modes and task scope.")
        for tid, spec in self.tasks.items():
            keys(spec, ("topic",), ("intent", "session", "signals", "pin", "benefit", "cost", "budget", "control"))
            require(identifier(spec["topic"]) and spec.get("intent", "independent") in
                    ("followup", "explore", "independent") and spec.get("pin", "fresh") in MODES
                    and strings(spec.get("signals", [])) and set(spec.get("signals", [])) <=
                    {"noisy", "scope_changed", "goal_changed", "stalled", "drift"}
                    and all(natural(spec[k]) for k in ("benefit", "cost", "budget") if k in spec)
                    and ("benefit" in spec) == ("cost" in spec), "Invalid task policy.")
            if "control" in spec:
                control = spec["control"]
                keys(control, ("worker", "model", "version"))
                require(all(identifier(v) for v in control.values()), "Expected one versioned baseline.")
            if "session" in spec or spec.get("pin") in ("continue", "fork"):
                require(identifier(spec.get("session")) and jobs[tid].get("owner"),
                        "Bind the original session to an explicit task owner.")
        self.doc = context_store.latest(knowledge, plan) if knowledge else None
        self.sessions, feedback = context_feedback.history(knowledge, now) if knowledge else ({}, [])
        require(isinstance(config.get("history", []), list), "Expected a list of observations.")
        self.records = observations(config.get("history", []) + feedback, now, days)
        self.fingerprint = digest([config, feedback, self.doc and digest(self.doc), [r["run"] for r in self.records]])
        self.registered = {d["job"]: d["receipt"]["worker"] for s in self.sessions.values() for d in s["seen"]}
        self.by_model = defaultdict(list)
        self.parallel = defaultdict(list)
        for r in self.records:
            self.by_model[tuple(r[k] for k in FIELDS)].append(r)
            if "parallel" in r:
                self.parallel[tuple(r[k] for k in FIELDS[:3])].append(r)

    def hold(self, task):
        spec = self.tasks.get(task["id"], {})
        if task["action"] != "audit" and not task.get("owner") and "benefit" in spec and spec["benefit"] <= spec["cost"]:
            return "handoff_cost"
        return None

    def expand(self, candidate, task, endpoint):
        from assignment import ROLES
        name, tid, action = candidate["worker"], task["id"], task["action"]
        if name not in self.workers:
            return [], "profile_missing"
        spec = self.tasks.get(tid, {"topic": action})
        facts = effective(endpoint, "models", self.now)
        if facts["conflict"] or facts["state"] in ("unsupported", "stale"):
            return [], "model_unverified"
        results = []
        reason = "model_unverified"
        auth = self.doc and self.doc["tasks"][tid]["destinations"].get(name)
        from context_sync import transport_for
        native = auth and transport_for(self.plan, task, name, auth) == "native"
        if native and name not in ("antigravity-cli", "devin-cli"):
            return [], "model_unverified"
        if ("session" not in spec and task.get("owner") == name and
                spec.get("intent") in ("followup", "explore")):
            compatible = [sid for (worker, sid), info in self.sessions.items()
                          if worker == name and info["topic"] == spec["topic"] and info["usable"]
                          and info["revision"] == self.config["revision"] and info["role"] == ROLES[action][0]]
            if len(compatible) == 1:
                spec = dict(spec, session=compatible[0])
        last = self.sessions.get((name, spec.get("session")))
        for model, m in self.workers[name]["models"].items():
            if tid not in m["tasks"] or facts["value"] is not None and model not in facts["value"]:
                continue
            if native and name == "devin-cli":
                from devin_adapter import MODEL
                if model != MODEL:
                    continue
            if "observed_at" in m:
                at = utc(m["observed_at"])
                if not at <= self.now < at + timedelta(minutes=15):
                    reason = "model_unverified"
                    continue
            key = name, model, m["version"]
            rows = self.by_model[(*key, action)]
            metrics = profile(rows, spec["topic"])
            if "budget" in spec:
                price = effective(endpoint, "cost_minor", self.now)
                if price["conflict"] or price["value"] is None or price["value"] > spec["budget"]:
                    reason = "budget"
                    continue
            prior = None
            if last and auth:
                import context_feedback
                prior = dict(usable=last["usable"] and last["role"] == ROLES[action][0]
                             and last["topic"] == spec["topic"] and
                             context_feedback.permitted(last["seen"], auth),
                             changed=last["revision"] != self.doc["revision"] or
                             last["goal"] != digest(dict(kind="goal", body=self.doc["items"]["goal"]["body"])) or
                             (last.get("model"), last.get("version")) != key[1:])
            if native and model != m["version"]:
                continue
            modes = ["fresh"] if native else m["modes"]
            session = choose_session(spec, modes, rows, prior, action)
            if session is None:
                reason = "session_unverified"
                continue
            parallel = self.parallel[key]
            split = [r["ok"] for r in parallel if r["parallel"]]
            solo = [r["ok"] for r in parallel if not r["parallel"]]
            throttle = (len(split) >= 3 and len(solo) >= 3 and
                        sum(solo) / len(solo) - sum(split) / len(split) >= .2)
            results.append(dict(candidate, model=model, version=m["version"], proof=m["proof"],
                                topic=spec["topic"], profile=metrics, session=session,
                                capacity=1 if throttle else self.workers[name]["slots"],
                                throttled=throttle))
        return results, reason

    def paired_options(self, task, candidates):
        control = self.tasks.get(task["id"], {}).get("control")
        if not control:
            return candidates, []
        def key(c):
            return tuple(c[k] for k in FIELDS[:3])
        baseline = next((c for c in candidates if key(c) == key(control)), None)
        if baseline is None:
            return [], [dict(reason="control_ineligible", promote=False)]
        def rows(opt):
            return [r for r in self.by_model[(*key(opt), task["action"])]
                    if r["topic"] == opt["topic"] and r.get("mode", "fresh") == opt["session"]["mode"]]
        decisions, eligible = [], []
        for c in candidates:
            if c is baseline:
                continue
            result = comparison(rows(baseline), rows(c), self.tolerance)
            decisions.append(dict(result, worker=c["worker"], model=c["model"], version=c["version"]))
            if result["promote"]:
                eligible.append(c)
        # The fixed control remains the fallback when an alternative is occupied.
        ranked = self.prioritize(eligible)
        if not any(c["worker"] == baseline["worker"] for c in ranked):
            baseline["weight"] = 1
            for c in ranked:
                c["weight"] += 1
            ranked.append(baseline)
        return ranked, decisions

    def prioritize(self, candidates):
        # One alternative per worker. Keep costs comparable only within the tolerance band.
        ranked = rank(candidates, self.tolerance)
        best = {}
        for i, opt in enumerate(ranked):
            opt["weight"] = len(ranked) - i
            best.setdefault(opt["worker"], opt)
        return list(best.values())


def selected(report, tid):
    row = next((r for r in report["tasks"] if r["id"] == tid), None)
    require(row and row["decision"] == "offer" and row["selected"], "No eligible adaptive offer.")
    return row["allocation"]


def comparison(control, alternative, tolerance=0):
    """Each pair must be independently identified and evaluated on the same task."""
    def by_case(rows):
        grouped = defaultdict(list)
        for row in rows:
            if row.get("case"):
                grouped[(row["action"], row["topic"], row.get("mode", "fresh"), row["case"])].append(row)
        return grouped

    left, right = by_case(control), by_case(alternative)
    common = left.keys() & right.keys()
    paired = [(left[k][0], right[k][0]) for k in sorted(common)
              if len(left[k]) == len(right[k]) == 1 and left[k][0]["run"] != right[k][0]["run"]]
    n = len(paired)
    out = dict(pairs=n, ambiguous=len(common) - n, promote=False, reason="insufficient_pairs",
               quality_delta_bp=None, cost_delta=None, seconds_delta=None, rework_delta=None)
    if not n:
        return out
    solved = sum(b["ok"] - a["ok"] for a, b in paired)
    out["quality_delta_bp"] = round(solved * 10000 / n)
    for metric in METRICS:
        if all(metric in a and metric in b for a, b in paired):
            out[metric + "_delta"] = sum(b[metric] - a[metric] for a, b in paired)
    if n < 3:
        return out
    if solved * 100 < -tolerance * n:
        return dict(out, reason="quality")
    if out["cost_delta"] is None or out["seconds_delta"] is None:
        return dict(out, reason="incomplete_measurements")
    if out["cost_delta"] > 0 or out["seconds_delta"] > 0 or (out["rework_delta"] or 0) > 0:
        return dict(out, reason="regression")
    if solved > 0 or out["cost_delta"] < 0 or out["seconds_delta"] < 0:
        return dict(out, promote=True, reason="paired_improvement")
    return dict(out, reason="no_gain")
