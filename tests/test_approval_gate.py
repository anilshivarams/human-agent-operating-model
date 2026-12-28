import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gates"))

import approval_gate as ag  # noqa: E402

ARTIFACT = "resource \"null_resource\" \"demo\" {}\n"
SHA = ag.sha256_text(ARTIFACT)


def stamp(gate, verdict, at, sha=SHA, reviewer=None, **extra):
    return {"gate": gate, "verdict": verdict, "stamp_id": f"{gate.upper()}-{at[-9:-1]}",
            "reviewer": reviewer or f"{gate}-reviewer", "sha256": sha, "at": at, **extra}


def base_request(**overrides):
    request = {
        "tier": 2, "action_class": "merge-nonprod-iac", "author": "platform-worker",
        "artifact_text": ARTIFACT, "frozen_sha256": SHA, "now": "2026-12-20T12:00:00Z",
        "action": "Merge PR #7", "target": "azure/sub-nonprod/aks-dev-01", "reason": "synthetic test",
        "stamps": [
            stamp("quality", "PASS", "2026-12-20T09:00:00Z", score=90),
            stamp("legal", "CLEAR", "2026-12-20T09:10:00Z"),
            stamp("security", "SAFE", "2026-12-20T09:20:00Z"),
        ],
        "approval": {"decision": "YES", "sha256": SHA, "action": "Merge PR #7",
                     "target": "azure/sub-nonprod/aks-dev-01", "at": "2026-12-20T09:30:00Z"},
    }
    request.update(overrides)
    return request


class ApprovalGateTests(unittest.TestCase):
    def test_fully_gated_tier2_with_bound_yes_is_allowed(self):
        self.assertEqual(ag.evaluate(base_request()).outcome, ag.ALLOW)

    def test_edit_after_freeze_waits(self):
        decision = ag.evaluate(base_request(artifact_text=ARTIFACT + "# edit\n"))
        self.assertEqual(decision.outcome, ag.WAIT)
        self.assertIn("changed after freeze", decision.reasons[0])

    def test_stamps_on_older_hash_are_stale(self):
        old = "0" * 64
        request = base_request()
        request["stamps"][1]["sha256"] = old
        decision = ag.evaluate(request)
        self.assertEqual(decision.outcome, ag.WAIT)
        self.assertEqual(decision.stale, [request["stamps"][1]["stamp_id"]])

    def test_yes_given_before_latest_stamp_is_stale(self):
        request = base_request()
        request["approval"]["at"] = "2026-12-20T09:15:00Z"
        decision = ag.evaluate(request)
        self.assertEqual(decision.outcome, ag.WAIT)
        self.assertIn("approval was given before the latest gate stamp", decision.reasons)

    def test_yes_bound_to_older_hash_is_rejected(self):
        request = base_request()
        request["approval"]["sha256"] = "f" * 64
        self.assertEqual(ag.evaluate(request).outcome, ag.WAIT)

    def test_yes_for_different_target_is_rejected(self):
        request = base_request()
        request["approval"]["target"] = "azure/sub-prod/aks-prod-01"
        self.assertEqual(ag.evaluate(request).outcome, ag.WAIT)

    def test_declined_is_final(self):
        request = base_request()
        request["approval"]["decision"] = "DECLINED"
        self.assertEqual(ag.evaluate(request).outcome, ag.DENY)

    def test_self_review_is_ignored(self):
        request = base_request()
        request["stamps"][0]["reviewer"] = "platform-worker"
        decision = ag.evaluate(request)
        self.assertEqual(decision.outcome, ag.WAIT)
        self.assertTrue(any("never reviews its own work" in r for r in decision.reasons))

    def test_quality_below_threshold_waits(self):
        request = base_request()
        request["stamps"][0]["score"] = 74
        self.assertEqual(ag.evaluate(request).outcome, ag.WAIT)

    def test_security_danger_denies(self):
        request = base_request()
        request["stamps"][2]["verdict"] = "DANGER"
        self.assertEqual(ag.evaluate(request).outcome, ag.DENY)

    def test_legal_block_escalates(self):
        request = base_request()
        request["stamps"][1]["verdict"] = "BLOCK"
        self.assertEqual(ag.evaluate(request).outcome, ag.ESCALATE)

    def test_two_legal_fixes_escalate_even_across_revisions(self):
        request = base_request()
        request["stamps"] += [stamp("legal", "FIX", "2026-12-19T09:00:00Z", sha="a" * 64),
                              stamp("legal", "FIX", "2026-12-19T10:00:00Z", sha="b" * 64)]
        self.assertEqual(ag.evaluate(request).outcome, ag.ESCALATE)

    def test_out_of_order_gates_wait(self):
        request = base_request()
        request["stamps"][2]["at"] = "2026-12-20T09:05:00Z"
        decision = ag.evaluate(request)
        self.assertEqual(decision.outcome, ag.WAIT)
        self.assertIn("gates run in order", decision.reasons[-1])

    def test_tier3_is_always_denied(self):
        self.assertEqual(ag.evaluate(base_request(tier=3)).outcome, ag.DENY)

    def test_tier0_needs_no_stamps(self):
        self.assertEqual(ag.evaluate(base_request(tier=0, stamps=[], approval=None)).outcome, ag.ALLOW)

    def test_tier1_needs_only_quality(self):
        request = base_request(tier=1, approval=None)
        request["stamps"] = request["stamps"][:1]
        self.assertEqual(ag.evaluate(request).outcome, ag.ALLOW)

    def test_valid_standing_approval_covers_matching_target(self):
        rule = {"id": "SA-1", "action_class": "merge-nonprod-iac", "target_scope": "azure/sub-nonprod/*",
                "owner": "human-leader", "until": "2026-12-31T00:00:00Z"}
        decision = ag.evaluate(base_request(approval=None, standing_approvals=[rule]))
        self.assertEqual(decision.outcome, ag.ALLOW)

    def test_expired_or_out_of_scope_standing_approval_waits(self):
        expired = {"id": "SA-2", "action_class": "merge-nonprod-iac", "target_scope": "azure/sub-nonprod/*",
                   "owner": "human-leader", "until": "2026-12-01T00:00:00Z"}
        wrong_scope = dict(expired, id="SA-3", target_scope="azure/sub-prod/*", until="2027-01-31T00:00:00Z")
        decision = ag.evaluate(base_request(approval=None, standing_approvals=[expired, wrong_scope]))
        self.assertEqual(decision.outcome, ag.WAIT)
        self.assertIn("standing approval SA-2 expired", decision.reasons)

    def test_standing_approval_without_until_is_ignored(self):
        rule = {"id": "SA-4", "action_class": "merge-nonprod-iac", "target_scope": "*", "owner": "human-leader"}
        self.assertEqual(ag.evaluate(base_request(approval=None, standing_approvals=[rule])).outcome, ag.WAIT)

    def test_missing_approval_renders_one_look_ask(self):
        decision = ag.evaluate(base_request(approval=None))
        self.assertIn("ACTION: Merge PR #7\nTARGET: azure/sub-nonprod/aks-dev-01", decision.reasons[-1])

    def test_invalid_requests_raise(self):
        with self.assertRaises(ag.RequestError):
            ag.evaluate({"tier": 2})
        bad = base_request()
        bad["stamps"][0]["verdict"] = "LGTM"
        with self.assertRaises(ag.RequestError):
            ag.evaluate(bad)
        with self.assertRaises(ag.RequestError):
            ag.evaluate(base_request(now="2026-12-20T12:00:00"))


class CliTests(unittest.TestCase):
    def run_cli(self, name):
        return subprocess.run([sys.executable, str(ROOT / "gates" / "approval_gate.py"),
                               str(ROOT / "examples" / name)], capture_output=True, text=True)

    def test_example_tier2_request_is_allowed(self):
        result = self.run_cli("gate-request-tier2.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["outcome"], "ALLOW")

    def test_example_stale_approval_waits(self):
        result = self.run_cli("gate-request-stale-approval.json")
        self.assertEqual(result.returncode, 10, result.stderr)
        self.assertIn("approval was given before the latest gate stamp", json.loads(result.stdout)["reasons"])


if __name__ == "__main__":
    unittest.main()
