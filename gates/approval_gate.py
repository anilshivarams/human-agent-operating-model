#!/usr/bin/env python3
"""Hash-bound approval gate: a runnable reference for gates/review-gate.md.

Evaluates whether an agent action may execute under the risk-tier matrix in
gates/approval-matrix.md. Every reviewer stamp and every human approval is
bound to the artifact sha256, so any edit after review or approval makes them
stale and the action waits. A human YES given before the latest gate stamp is
also stale: the human must approve what was actually reviewed.

Stdlib only. Deterministic: callers pass "now" for expiry checks.

Usage:
    python3 gates/approval_gate.py examples/gate-request-tier2.json
Exit codes: 0 ALLOW, 10 WAIT, 20 ESCALATE, 30 DENY, 2 invalid request.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ALLOW, WAIT, ESCALATE, DENY = "ALLOW", "WAIT", "ESCALATE", "DENY"
EXIT_CODES = {ALLOW: 0, WAIT: 10, ESCALATE: 20, DENY: 30}
QUALITY_PASS_SCORE = 75
GATE_ORDER = ("quality", "legal", "security")
VALID_VERDICTS = {
    "quality": {"PASS", "FAIL"},
    "legal": {"CLEAR", "FIX", "BLOCK"},
    "security": {"SAFE", "DANGER"},
}
ASK_FIELDS = ("action", "target", "reason")


class RequestError(ValueError):
    """Raised when a gate request is malformed."""


@dataclass
class Decision:
    outcome: str
    reasons: list[str] = field(default_factory=list)
    sha256: str = ""
    stale: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"outcome": self.outcome, "sha256": self.sha256,
                "reasons": self.reasons, "stale": self.stale}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_time(value: str, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise RequestError(f"{label}: invalid ISO 8601 timestamp {value!r}") from exc
    if parsed.tzinfo is None:
        raise RequestError(f"{label}: timestamp must carry a timezone")
    return parsed


def render_ask(request: dict) -> str:
    """Render the one-look ACTION / TARGET / REASON / UNTIL approval ask."""
    missing = [k for k in ASK_FIELDS if not str(request.get(k, "")).strip()]
    if missing:
        raise RequestError(f"approval ask missing fields: {', '.join(missing)}")
    lines = [f"ACTION: {request['action']}", f"TARGET: {request['target']}",
             f"REASON: {request['reason']}"]
    if request.get("until"):
        lines.append(f"UNTIL: {request['until']}")
    return "\n".join(lines)


def _validate(request: dict) -> None:
    for key in ("tier", "author", "artifact_text", "frozen_sha256", "now", *ASK_FIELDS):
        if key not in request:
            raise RequestError(f"missing required field: {key}")
    if request["tier"] not in (0, 1, 2, 3):
        raise RequestError("tier must be 0, 1, 2 or 3")
    for i, stamp in enumerate(request.get("stamps", [])):
        gate = stamp.get("gate")
        if gate not in VALID_VERDICTS:
            raise RequestError(f"stamps[{i}]: unknown gate {gate!r}")
        if stamp.get("verdict") not in VALID_VERDICTS[gate]:
            raise RequestError(f"stamps[{i}]: invalid {gate} verdict {stamp.get('verdict')!r}")
        for key in ("stamp_id", "reviewer", "sha256", "at"):
            if key not in stamp:
                raise RequestError(f"stamps[{i}]: missing {key}")


def _latest(stamps: list[dict], gate: str) -> dict | None:
    matching = [s for s in stamps if s["gate"] == gate]
    return max(matching, key=lambda s: s["_at"]) if matching else None


def evaluate(request: dict) -> Decision:
    """Return the gate decision for one proposed action."""
    _validate(request)
    now = parse_time(request["now"], "now")
    current = sha256_text(request["artifact_text"])
    decision = Decision(outcome=WAIT, sha256=current)

    if request["tier"] == 3:
        decision.outcome = DENY
        decision.reasons.append("Tier 3 action class is hard-denied; no stamp or approval can override it")
        return decision
    if request["frozen_sha256"] != current:
        decision.reasons.append("artifact changed after freeze; re-freeze and restart the gate")
        return decision
    if request["tier"] == 0:
        decision.outcome = ALLOW
        decision.reasons.append("Tier 0 read-only or internal draft; autonomous within scoped connectors")
        return decision

    live: list[dict] = []
    for stamp in request.get("stamps", []):
        stamp = dict(stamp, _at=parse_time(stamp["at"], f"stamp {stamp['stamp_id']}"))
        if stamp["reviewer"] == request["author"]:
            decision.reasons.append(f"{stamp['stamp_id']} ignored: an agent never reviews its own work")
        elif stamp["sha256"] != current:
            decision.stale.append(stamp["stamp_id"])
        else:
            live.append(stamp)
    if decision.stale:
        decision.reasons.append(f"stale stamps bound to an older artifact hash: {', '.join(decision.stale)}")

    fixes = sum(1 for s in request.get("stamps", []) if s["gate"] == "legal" and s["verdict"] == "FIX")
    if any(s["gate"] == "security" and s["verdict"] == "DANGER" for s in live):
        decision.outcome = DENY
        decision.reasons.append("Security DANGER halts execution immediately")
        return decision
    if any(s["gate"] == "legal" and s["verdict"] == "BLOCK" for s in live):
        decision.outcome = ESCALATE
        decision.reasons.append("Legal BLOCK escalates directly to the human leader")
        return decision
    if fixes >= 2:
        decision.outcome = ESCALATE
        decision.reasons.append(f"{fixes} Legal FIX rulings on this artifact escalate to the human leader")
        return decision

    quality = _latest(live, "quality")
    if not quality or quality["verdict"] != "PASS" or int(quality.get("score", 0)) < QUALITY_PASS_SCORE:
        decision.reasons.append(f"needs a current Quality PASS >= {QUALITY_PASS_SCORE}/100")
        return decision
    if request["tier"] == 1:
        decision.outcome = ALLOW
        decision.reasons.append("Tier 1 reversible change with current Quality PASS")
        return decision

    chain = [quality]
    for gate, needed in (("legal", "CLEAR"), ("security", "SAFE")):
        stamp = _latest(live, gate)
        if not stamp or stamp["verdict"] != needed:
            decision.reasons.append(f"needs a current {gate.title()} {needed} stamp")
            return decision
        if stamp["_at"] < chain[-1]["_at"]:
            decision.reasons.append(f"{gate} stamp predates the {chain[-1]['gate']} stamp; gates run in order")
            return decision
        chain.append(stamp)

    return _human_signoff(request, decision, chain[-1]["_at"], now)


def _human_signoff(request: dict, decision: Decision, last_stamp: datetime, now: datetime) -> Decision:
    approval = request.get("approval")
    if approval:
        approved_at = parse_time(approval.get("at", ""), "approval")
        if approval.get("decision") == "DECLINED":
            decision.outcome = DENY
            decision.reasons.append("human declined; final, never retried through another tool")
            return decision
        checks = [
            (approval.get("decision") == "YES", "approval is not an explicit YES"),
            (approval.get("sha256") == decision.sha256, "approval is bound to an older artifact hash"),
            (approval.get("action") == request["action"] and approval.get("target") == request["target"],
             "approval does not name this exact ACTION and TARGET"),
            (approved_at >= last_stamp, "approval was given before the latest gate stamp"),
        ]
        failed = [msg for ok, msg in checks if not ok]
        if not failed:
            decision.outcome = ALLOW
            decision.reasons.append("triple gate current and explicit human YES bound to this hash")
            return decision
        decision.reasons.extend(failed)

    for rule in request.get("standing_approvals", []):
        if not all(rule.get(k) for k in ("action_class", "target_scope", "owner", "until")):
            decision.reasons.append(f"standing approval {rule.get('id', '?')} lacks action class, scope, owner or UNTIL")
            continue
        if rule["action_class"] != request.get("action_class"):
            continue
        if not fnmatch.fnmatchcase(request["target"], rule["target_scope"]):
            continue
        if parse_time(rule["until"], f"standing approval {rule.get('id', '?')}") <= now:
            decision.reasons.append(f"standing approval {rule.get('id', '?')} expired")
            continue
        decision.outcome = ALLOW
        decision.reasons.append(f"covered by non-expired standing approval {rule.get('id', '?')}")
        return decision

    if not approval:
        decision.reasons.append("Tier 2 needs an explicit human YES; ask:\n" + render_ask(request))
    return decision


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("request", type=Path, help="gate request JSON file")
    args = parser.parse_args(argv)
    try:
        request = json.loads(args.request.read_text(encoding="utf-8"))
        if "artifact_path" in request and "artifact_text" not in request:
            request["artifact_text"] = (args.request.parent / request["artifact_path"]).read_text(encoding="utf-8")
        decision = evaluate(request)
    except (OSError, json.JSONDecodeError, RequestError) as exc:
        print(f"invalid request: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(decision.to_dict(), indent=2))
    return EXIT_CODES[decision.outcome]


if __name__ == "__main__":
    sys.exit(main())
