#!/usr/bin/env python3
"""Outcome-based review of agent spend for the Coordinator's weekly audit.

Stdlib only and deterministic. See docs/outcome-review.md for the input schema.
Exit codes: 0 OK, 10 REVIEW, 2 invalid input.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from fractions import Fraction
from pathlib import Path

SCALE = 1_000_000
TASK_TYPES = {"feature", "bug_fix", "refactor", "investigation", "review", "operations", "unknown"}
COMPLEXITIES = {"low", "medium", "high"}
OUTCOMES = {"accepted", "pending", "rejected", "reverted", "inconclusive", "off_topic"}
TERMINAL = {"accepted", "rejected", "reverted", "inconclusive", "off_topic"}
UNPRODUCTIVE = {"rejected", "reverted", "inconclusive", "off_topic"}
BUCKETS = ("accepted", "pending", "unverified", "rejected", "reverted",
           "inconclusive", "off_topic")
EXIT_CODES = {"OK": 0, "REVIEW": 10}


class InputError(ValueError):
    """Raised when the ledger is malformed or does not reconcile."""


def _obj(value, label, required, optional=()):
    if not isinstance(value, dict):
        raise InputError(f"{label}: expected an object")
    missing = set(required) - set(value)
    extra = set(value) - set(required) - set(optional)
    if missing:
        raise InputError(f"{label}: missing fields: {', '.join(sorted(missing))}")
    if extra:
        raise InputError(f"{label}: unknown fields: {', '.join(sorted(map(str, extra)))}")
    return value


def _list(value, label):
    if not isinstance(value, list):
        raise InputError(f"{label}: expected a list")
    return value


def _id(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}", value):
        raise InputError(f"{label}: expected a short identifier using letters, digits, _, ., : or -")
    return value


def _enum(value, choices, label):
    if not isinstance(value, str) or value not in choices:
        raise InputError(f"{label}: expected one of {', '.join(sorted(choices))}")
    return value


def _number(value, label, maximum=1_000_000_000):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise InputError(f"{label}: expected a non-negative decimal string or number")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise InputError(f"{label}: invalid decimal") from exc
    if not number.is_finite() or number < 0 or number > maximum:
        raise InputError(f"{label}: must be finite and between 0 and {maximum}")
    return number


def _round(value: Fraction) -> int:
    """Round a non-negative fraction to the nearest integer, half up."""
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


def _money(value, label):
    number = _number(value, label)
    scaled = Fraction(number) * SCALE
    if scaled.denominator != 1:
        raise InputError(f"{label}: at most 6 decimal places are supported")
    return int(scaled)


def _int(value, label, minimum=0, maximum=1_000_000):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise InputError(f"{label}: expected an integer between {minimum} and {maximum}")
    return value


def _time(value, label):
    try:
        if not isinstance(value, str):
            raise ValueError("not a string")
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InputError(f"{label}: invalid ISO 8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InputError(f"{label}: timestamp must carry a timezone")
    return parsed


def fmt(units: int) -> str:
    whole, frac = divmod(units, SCALE)
    tail = f"{frac:06d}".rstrip("0").ljust(2, "0")
    return f"{whole}.{tail}"


def _ratio(numerator, denominator):
    if not denominator:
        return None
    with localcontext() as ctx:
        ctx.prec = 28
        return str((Decimal(numerator) / Decimal(denominator)).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP))


def _unit(cost, count):
    return fmt(_round(Fraction(cost, count))) if count else None


def allocate(cost: int, weights: dict[str, int]) -> dict[str, int]:
    """Split integer micro-units exactly using the largest remainder method."""
    if not weights:
        raise InputError("allocation needs at least one task")
    total = sum(weights.values())
    parts, remainders = {}, {}
    for key, weight in weights.items():
        parts[key], remainders[key] = divmod(cost * weight, total)
    remaining = cost - sum(parts.values())
    for key in sorted(weights, key=lambda k: (-remainders[k], k))[:remaining]:
        parts[key] += 1
    return parts


DEFAULT_POLICY = {
    "settlement_hours": 48,
    "pending_hours": 72,
    "max_unattributed_share": "0.05",
    "max_unproductive_share": "0.20",
    "task_cost_limit": "250",
    "peer_cost_ratio": "2",
    "min_peer_tasks": 3,
    "min_trial_cases": 5,
    "min_trial_savings": "0.10",
}


def _policy(raw):
    _obj(raw, "policy", (), DEFAULT_POLICY)
    p = {**DEFAULT_POLICY, **raw}
    result = {}
    for key in ("settlement_hours", "pending_hours"):
        result[key] = _int(p[key], f"policy.{key}", 0, 8760)
    for key in ("min_peer_tasks", "min_trial_cases"):
        result[key] = _int(p[key], f"policy.{key}", 1, 100000)
    for key in ("max_unattributed_share", "max_unproductive_share", "min_trial_savings"):
        result[key] = Fraction(_number(p[key], f"policy.{key}", 1))
    result["task_cost_limit"] = _money(p["task_cost_limit"], "policy.task_cost_limit")
    result["peer_cost_ratio"] = Fraction(_number(p["peer_cost_ratio"], "policy.peer_cost_ratio", 1000))
    if result["peer_cost_ratio"] <= 1:
        raise InputError("policy.peer_cost_ratio: must be greater than 1")
    return result


def _metrics(tasks, unattributed=0):
    buckets = {b: {"model": 0, "human": 0, "tasks": 0} for b in BUCKETS}
    model = human = 0
    for task in tasks:
        b = buckets[task["effective"]]
        b["model"] += task["model"]
        b["human"] += task["human"]
        b["tasks"] += 1
        model += task["model"]
        human += task["human"]
    total = model + human + unattributed
    accepted = buckets["accepted"]["tasks"]
    terminal = sum(1 for t in tasks if t["effective"] in TERMINAL)
    rendered = {
        name: {"tasks": b["tasks"], "model_cost": fmt(b["model"]),
               "human_review_cost": fmt(b["human"]), "total_cost": fmt(b["model"] + b["human"])}
        for name, b in buckets.items()
    }
    if unattributed:
        rendered["unattributed"] = {
            "tasks": 0, "model_cost": fmt(unattributed), "human_review_cost": fmt(0),
            "total_cost": fmt(unattributed),
        }
    return {
        "tasks": len(tasks),
        "accepted_tasks": accepted,
        "acceptance_rate_terminal": _ratio(accepted, terminal),
        "model_cost": fmt(model + unattributed),
        "human_review_cost": fmt(human),
        "total_cost": fmt(total),
        "cost_per_accepted_task": _unit(total, accepted),
        "outcomes": rendered,
    }


def _trials(raw, hourly, policy):
    reports, seen = [], set()
    for i, trial in enumerate(_list(raw, "model_trials")):
        label = f"model_trials[{i}]"
        _obj(trial, label, ("id", "task_type", "complexity", "baseline_model",
                            "candidate_model", "split", "cases"))
        tid = _id(trial["id"], f"{label}.id")
        if tid in seen:
            raise InputError(f"{label}: duplicate trial id {tid}")
        seen.add(tid)
        task_type = _enum(trial["task_type"], TASK_TYPES, f"{label}.task_type")
        complexity = _enum(trial["complexity"], COMPLEXITIES, f"{label}.complexity")
        baseline = _id(trial["baseline_model"], f"{label}.baseline_model")
        candidate = _id(trial["candidate_model"], f"{label}.candidate_model")
        if baseline == candidate:
            raise InputError(f"{label}: baseline and candidate models must differ")
        if trial["split"] != "held_out":
            raise InputError(f"{label}: model trials must use split held_out")
        cases = _list(trial["cases"], f"{label}.cases")
        case_ids = set()
        totals = {side: {"accepted": 0, "cost": 0, "critical": 0}
                  for side in ("baseline", "candidate")}
        regressions = 0
        for j, case in enumerate(cases):
            cl = f"{label}.cases[{j}]"
            _obj(case, cl, ("id", "baseline", "candidate"))
            cid = _id(case["id"], f"{cl}.id")
            if cid in case_ids:
                raise InputError(f"{cl}: duplicate case id {cid}")
            case_ids.add(cid)
            for side in ("baseline", "candidate"):
                result = _obj(case[side], f"{cl}.{side}",
                              ("accepted", "model_cost", "human_review_minutes", "critical_failure"))
                for flag_name in ("accepted", "critical_failure"):
                    if not isinstance(result[flag_name], bool):
                        raise InputError(f"{cl}.{side}.{flag_name}: expected a boolean")
                if result["accepted"] and result["critical_failure"]:
                    raise InputError(f"{cl}.{side}: a critical failure cannot be accepted")
                minutes = _number(result["human_review_minutes"], f"{cl}.{side}.human_review_minutes", 1_000_000)
                totals[side]["accepted"] += int(result["accepted"])
                totals[side]["critical"] += int(result["critical_failure"])
                totals[side]["cost"] += (_money(result["model_cost"], f"{cl}.{side}.model_cost")
                                         + _round(Fraction(minutes) * hourly / 60))
            if case["baseline"]["accepted"] and not case["candidate"]["accepted"]:
                regressions += 1

        base, cand = totals["baseline"], totals["candidate"]
        reasons = []
        if len(cases) < policy["min_trial_cases"]:
            reasons.append("not enough paired held-out cases")
        if task_type == "unknown":
            reasons.append("task type is unknown")
        if cand["critical"]:
            reasons.append("candidate has critical failures")
        if cand["accepted"] < base["accepted"]:
            reasons.append("candidate accepted fewer cases than baseline")
        if not cand["accepted"]:
            reasons.append("candidate has no accepted cases")
        saved = base["cost"] - cand["cost"]
        if base["cost"] == 0 or saved <= 0 or Fraction(saved, base["cost"]) < policy["min_trial_savings"]:
            reasons.append("total cost saving, including human review, is below the required threshold")
        report = {
            "id": tid, "task_type": task_type, "complexity": complexity,
            "baseline_model": baseline, "candidate_model": candidate,
            "paired_cases": len(cases), "acceptance_regressions": regressions,
            "decision": "KEEP_BASELINE" if reasons else "PROPOSE_CANARY",
            "reasons": reasons or ["held-out trial meets quality and cost thresholds; human approval required"],
        }
        for side in ("baseline", "candidate"):
            t = totals[side]
            report[side] = {
                "accepted": t["accepted"], "total_cost": fmt(t["cost"]),
                "cost_per_accepted_task": _unit(t["cost"], t["accepted"]),
                "critical_failures": t["critical"],
            }
        report["total_cost_saving_share"] = _ratio(saved, base["cost"])
        reports.append(report)
    return sorted(reports, key=lambda r: r["id"])


def evaluate(ledger: dict) -> dict:
    """Evaluate one task cohort without modifying the input ledger."""
    _obj(ledger, "ledger", ("period_start", "period_end", "as_of", "currency",
                            "billed_model_cost", "human_hourly_rate", "tasks", "runs"),
         ("policy", "model_trials"))
    start = _time(ledger["period_start"], "period_start")
    end = _time(ledger["period_end"], "period_end")
    now = _time(ledger["as_of"], "as_of")
    if not start < end:
        raise InputError("period_start must precede period_end")
    if now < start:
        raise InputError("as_of precedes period_start")
    currency = ledger["currency"]
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise InputError("currency: expected a three-letter uppercase currency code")
    billed = _money(ledger["billed_model_cost"], "billed_model_cost")
    hourly = _money(ledger["human_hourly_rate"], "human_hourly_rate")
    policy = _policy(ledger.get("policy", {}))
    findings = []

    def flag(code, subject, detail):
        findings.append({"code": code, "subject": subject, "detail": detail, "owner": "coordinator"})

    tasks = {}
    for i, raw in enumerate(_list(ledger["tasks"], "tasks")):
        label = f"tasks[{i}]"
        _obj(raw, label, ("id", "team", "type", "complexity", "started_at", "outcome",
                          "human_review_minutes"), ("verification",))
        tid = _id(raw["id"], f"{label}.id")
        if tid in tasks:
            raise InputError(f"{label}: duplicate task id {tid}")
        started = _time(raw["started_at"], f"{label}.started_at")
        if not start <= started < end:
            raise InputError(f"{label}: task started outside the reporting cohort")
        if started > now:
            raise InputError(f"{label}: task starts after as_of")
        outcome = _enum(raw["outcome"], OUTCOMES, f"{label}.outcome")
        minutes = _number(raw["human_review_minutes"], f"{label}.human_review_minutes", 1_000_000)
        verification = raw.get("verification")
        if "verification" in raw:
            _obj(verification, f"{label}.verification", ("reviewer", "evidence", "at"))
            verified_at = _time(verification["at"], f"{label}.verification.at")
            _id(verification["reviewer"], f"{label}.verification.reviewer")
            _id(verification["evidence"], f"{label}.verification.evidence")
            if not started <= verified_at <= now:
                raise InputError(f"{label}: verification is outside the task timeline")
        tasks[tid] = {
            "id": tid, "team": _id(raw["team"], f"{label}.team"),
            "type": _enum(raw["type"], TASK_TYPES, f"{label}.type"),
            "complexity": _enum(raw["complexity"], COMPLEXITIES, f"{label}.complexity"),
            "started": started, "effective": outcome, "verification": verification,
            "model": 0, "human": _round(Fraction(minutes) * hourly / 60),
            "agents": set(), "runs": 0, "latest": started,
        }

    run_ids = set()
    model_total = unattributed = 0
    models = defaultdict(lambda: {"cost": 0, "runs": 0, "tasks": set()})
    for i, raw in enumerate(_list(ledger["runs"], "runs")):
        label = f"runs[{i}]"
        _obj(raw, label, ("id", "agent", "model", "at", "cost", "allocations"))
        rid = _id(raw["id"], f"{label}.id")
        if rid in run_ids:
            raise InputError(f"{label}: duplicate run id {rid}")
        run_ids.add(rid)
        agent = _id(raw["agent"], f"{label}.agent")
        model = _id(raw["model"], f"{label}.model")
        at = _time(raw["at"], f"{label}.at")
        if at > now or at < start:
            raise InputError(f"{label}: run is outside period_start to as_of")
        cost = _money(raw["cost"], f"{label}.cost")
        weights = {}
        for j, allocation in enumerate(_list(raw["allocations"], f"{label}.allocations")):
            al = f"{label}.allocations[{j}]"
            _obj(allocation, al, ("task", "weight"))
            tid = _id(allocation["task"], f"{al}.task")
            if tid not in tasks:
                raise InputError(f"{al}: unknown task {tid}")
            if tid in weights:
                raise InputError(f"{al}: duplicate allocation to {tid}")
            if at < tasks[tid]["started"]:
                raise InputError(f"{al}: run predates task {tid}")
            weights[tid] = _int(allocation["weight"], f"{al}.weight", 1)
        model_total += cost
        m = models[model]
        m["cost"] += cost
        m["runs"] += 1
        if not weights:
            if at >= end:
                raise InputError(f"{label}: unattributed run is outside the reporting period")
            unattributed += cost
            continue
        for tid, part in allocate(cost, weights).items():
            task = tasks[tid]
            task["model"] += part
            task["agents"].add(agent)
            task["runs"] += 1
            task["latest"] = max(task["latest"], at)
            m["tasks"].add(tid)

    if model_total != billed:
        raise InputError(
            f"billing mismatch: runs total {fmt(model_total)}, billed_model_cost {fmt(billed)}"
        )

    for tid in sorted(tasks):
        task = tasks[tid]
        if not task["runs"]:
            raise InputError(f"task {tid}: no agent runs recorded")
        verification = task["verification"]
        if task["effective"] == "accepted":
            reason = None
            if verification is None:
                reason = "acceptance has no verification evidence"
            elif verification["reviewer"] in task["agents"]:
                reason = "acceptance was verified by a contributing agent"
            elif _time(verification["at"], "verification.at") < task["latest"]:
                reason = "acceptance predates the latest agent run"
            if reason:
                task["effective"] = "unverified"
                flag("UNVERIFIED_ACCEPTANCE", tid, reason)
        total = task["model"] + task["human"]
        if total > policy["task_cost_limit"]:
            flag("HIGH_COST_TASK", tid, f"total cost {fmt(total)} exceeds {fmt(policy['task_cost_limit'])}")
        if task["effective"] == "pending" and now - task["started"] >= timedelta(hours=policy["pending_hours"]):
            flag("STALE_PENDING", tid, "task is still pending after the allowed review window")
        if task["effective"] == "reverted":
            flag("REVERTED_OUTCOME", tid, "previously accepted work was reverted; excluded from accepted tasks")
        if task["effective"] == "off_topic":
            flag("OFF_TOPIC_WORK", tid, "work was outside the assigned scope")
        if task["type"] == "unknown":
            flag("UNKNOWN_TASK_TYPE", tid, "classify this task before the next review")

    ordered = [tasks[k] for k in sorted(tasks)]
    total_cost = model_total + sum(t["human"] for t in ordered)
    if model_total and Fraction(unattributed, model_total) > policy["max_unattributed_share"]:
        flag("UNATTRIBUTED_SPEND", "ledger", f"unattributed model cost {fmt(unattributed)} exceeds policy share")
    unproductive = sum(t["model"] + t["human"] for t in ordered if t["effective"] in UNPRODUCTIVE)
    if total_cost and Fraction(unproductive, total_cost) > policy["max_unproductive_share"]:
        flag("UNPRODUCTIVE_SPEND", "ledger",
             f"rejected, reverted, inconclusive and off-topic cost {fmt(unproductive)} exceeds policy share")

    by_type, by_team = defaultdict(list), defaultdict(list)
    peers = defaultdict(lambda: defaultdict(list))
    for task in ordered:
        by_type[task["type"]].append(task)
        by_team[task["team"]].append(task)
        if task["effective"] in TERMINAL and task["type"] != "unknown":
            peers[(task["type"], task["complexity"])][task["team"]].append(task)

    for (task_type, complexity), teams in sorted(peers.items()):
        eligible = {}
        for team, items in teams.items():
            if len(items) >= policy["min_peer_tasks"]:
                accepted = sum(t["effective"] == "accepted" for t in items)
                cost = sum(t["model"] + t["human"] for t in items)
                eligible[team] = (cost, accepted)
        for team, (cost, accepted) in sorted(eligible.items()):
            others = [(Fraction(c, a), name) for name, (c, a) in eligible.items()
                      if name != team and a > 0]
            if not others:
                continue
            best, best_team = min(others)
            subject = f"{team}/{task_type}/{complexity}"
            if not accepted and cost > 0:
                flag("PEER_NO_ACCEPTED_WORK", subject,
                     f"no accepted tasks; peer {best_team} accepted comparable work")
            elif accepted and cost > 0 and Fraction(cost, accepted) >= policy["peer_cost_ratio"] * best:
                flag("PEER_COST_OUTLIER", subject,
                     f"cost per accepted task {_unit(cost, accepted)} vs {best_team} "
                     f"{fmt(_round(best))}; review task scope before coaching")

    provisional_reasons = []
    if now < end + timedelta(hours=policy["settlement_hours"]):
        provisional_reasons.append("reporting period or settlement window has not ended")
    open_count = sum(t["effective"] in {"pending", "unverified"} for t in ordered)
    if open_count:
        provisional_reasons.append(f"{open_count} task(s) pending or awaiting independent verification")

    findings.sort(key=lambda f: (f["code"], f["subject"]))
    return {
        "outcome": "REVIEW" if findings else "OK",
        "currency": currency,
        "period_start": ledger["period_start"],
        "period_end": ledger["period_end"],
        "as_of": ledger["as_of"],
        "provisional": bool(provisional_reasons),
        "provisional_reasons": provisional_reasons,
        "reconciliation": {"billed_model_cost": fmt(billed), "recorded_model_cost": fmt(model_total),
                           "matched": True},
        "overall": _metrics(ordered, unattributed),
        "by_task_type": {k: _metrics(v) for k, v in sorted(by_type.items())},
        "by_team": {k: _metrics(v) for k, v in sorted(by_team.items())},
        "by_model": {
            k: {"model_cost": fmt(v["cost"]), "runs": v["runs"], "distinct_tasks": len(v["tasks"])}
            for k, v in sorted(models.items())
        },
        "tasks": [
            {"id": t["id"], "outcome": t["effective"], "runs": t["runs"],
             "model_cost": fmt(t["model"]), "human_review_cost": fmt(t["human"]),
             "total_cost": fmt(t["model"] + t["human"])}
            for t in ordered
        ],
        "findings": findings,
        "model_trials": _trials(ledger.get("model_trials", []), hourly, policy),
    }


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _constant(value):
    raise InputError(f"invalid JSON constant: {value}")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal,
                      parse_constant=_constant, object_pairs_hook=_pairs)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ledger", type=Path, help="task, run and verification ledger JSON")
    parser.add_argument("--require-final", action="store_true",
                        help="return REVIEW if the report is provisional")
    args = parser.parse_args(argv)
    try:
        report = evaluate(load(args.ledger))
    except (OSError, UnicodeError, ValueError, OverflowError) as exc:
        print(f"invalid ledger: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    if args.require_final and report["provisional"]:
        return EXIT_CODES["REVIEW"]
    return EXIT_CODES[report["outcome"]]


if __name__ == "__main__":
    sys.exit(main())
