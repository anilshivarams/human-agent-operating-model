import copy
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))

import outcome_review as review  # noqa: E402


def task(tid="t1", outcome="accepted", team="team-a", kind="feature",
         complexity="medium", minutes=0):
    item = {
        "id": tid, "team": team, "type": kind, "complexity": complexity,
        "started_at": "2026-12-21T09:00:00Z", "outcome": outcome,
        "human_review_minutes": minutes,
    }
    if outcome == "accepted":
        item["verification"] = {
            "reviewer": "quality-reviewer", "evidence": f"evidence:{tid}",
            "at": "2026-12-23T09:00:00Z",
        }
    return item


def run(rid="r1", tid="t1", cost="10", model="frontier", agent="worker"):
    return {
        "id": rid, "agent": agent, "model": model, "at": "2026-12-21T10:00:00Z",
        "cost": cost, "allocations": [] if tid is None else [{"task": tid, "weight": 1}],
    }


def ledger(*pairs):
    pairs = pairs or ((task(), run()),)
    data = {
        "period_start": "2026-12-21T00:00:00Z",
        "period_end": "2026-12-28T00:00:00Z",
        "as_of": "2026-12-30T00:00:00Z",
        "currency": "USD", "billed_model_cost": "0",
        "human_hourly_rate": "60",
        "tasks": [copy.deepcopy(t) for t, _ in pairs if t is not None],
        "runs": [copy.deepcopy(r) for _, r in pairs if r is not None],
    }
    return reconcile(data)


def reconcile(data):
    data["billed_model_cost"] = str(sum((Decimal(str(r["cost"])) for r in data["runs"]), Decimal(0)))
    return data


def codes(report):
    return [f["code"] for f in report["findings"]]


def trial():
    def side(cost, minutes=0):
        return {"accepted": True, "model_cost": cost,
                "human_review_minutes": minutes, "critical_failure": False}
    return {
        "id": "trial-1", "task_type": "investigation", "complexity": "low",
        "baseline_model": "frontier", "candidate_model": "standard", "split": "held_out",
        "cases": [{"id": f"c{i}", "baseline": side("2"), "candidate": side("1")}
                  for i in range(5)],
    }


class AccountingTests(unittest.TestCase):
    def test_clean_accepted_task(self):
        report = review.evaluate(ledger())
        self.assertEqual(report["outcome"], "OK")
        self.assertFalse(report["provisional"])
        self.assertEqual(report["overall"]["cost_per_accepted_task"], "10.00")

    def test_retries_and_failures_are_included_in_unit_cost(self):
        data = ledger((task(), run()), (task("t2", "rejected"), run("r2", "t2", "30")))
        data["runs"].append(run("r3", "t1", "20"))
        report = review.evaluate(reconcile(data))
        self.assertEqual(report["overall"]["total_cost"], "60.00")
        self.assertEqual(report["overall"]["accepted_tasks"], 1)
        self.assertEqual(report["overall"]["cost_per_accepted_task"], "60.00")
        self.assertEqual(report["overall"]["acceptance_rate_terminal"], "0.5000")
        self.assertIn("UNPRODUCTIVE_SPEND", codes(report))

    def test_accepted_investigation_counts_without_a_pull_request(self):
        report = review.evaluate(ledger((task(kind="investigation"), run())))
        self.assertEqual(report["by_task_type"]["investigation"]["accepted_tasks"], 1)
        self.assertEqual(report["outcome"], "OK")

    def test_human_review_is_part_of_total_cost(self):
        report = review.evaluate(ledger((task(minutes="15"), run(cost="4"))))
        self.assertEqual(report["overall"]["human_review_cost"], "15.00")
        self.assertEqual(report["overall"]["cost_per_accepted_task"], "19.00")

    def test_shared_run_allocates_exact_micro_units(self):
        data = ledger((task("a"), run("r1", "a", "0.000001")), (task("b"), None), (task("c"), None))
        data["runs"][0]["allocations"] = [{"task": k, "weight": 1} for k in ("c", "b", "a")]
        report = review.evaluate(data)
        self.assertEqual([t["model_cost"] for t in report["tasks"]], ["0.000001", "0.00", "0.00"])
        self.assertEqual(report["by_model"]["frontier"]["distinct_tasks"], 3)

    def test_weighted_allocation_conserves_many_amounts(self):
        for cost in range(0, 200, 3):
            weights = {"a": 1, "b": 2, "c": 7}
            parts = review.allocate(cost, weights)
            self.assertEqual(sum(parts.values()), cost)
            self.assertTrue(all(v >= 0 for v in parts.values()))

    def test_shared_cost_across_task_types(self):
        data = ledger((task("a"), run("r1", "a", "12")),
                      (task("b", team="team-b", kind="review"), None))
        data["runs"][0]["allocations"] = [{"task": "a", "weight": 1}, {"task": "b", "weight": 3}]
        report = review.evaluate(data)
        self.assertEqual(report["by_team"]["team-a"]["total_cost"], "3.00")
        self.assertEqual(report["by_task_type"]["review"]["total_cost"], "9.00")

    def test_unattributed_spend_is_retained(self):
        report = review.evaluate(ledger((task(), run()), (None, run("r2", None, "5"))))
        self.assertEqual(report["overall"]["outcomes"]["unattributed"]["total_cost"], "5.00")
        self.assertEqual(report["overall"]["cost_per_accepted_task"], "15.00")
        self.assertIn("UNATTRIBUTED_SPEND", codes(report))

    def test_no_accepted_tasks_returns_null_unit_cost(self):
        report = review.evaluate(ledger((task(outcome="rejected"), run())))
        self.assertIsNone(report["overall"]["cost_per_accepted_task"])

    def test_empty_ledger(self):
        data = ledger()
        data.update(tasks=[], runs=[], billed_model_cost="0")
        report = review.evaluate(data)
        self.assertEqual(report["overall"]["total_cost"], "0.00")
        self.assertIsNone(report["overall"]["cost_per_accepted_task"])
        self.assertEqual(report["outcome"], "OK")

    def test_outcome_buckets_reconcile(self):
        data = review.load(ROOT / "examples" / "outcome-review.json")
        report = review.evaluate(data)
        overall = report["overall"]
        expected = Decimal(overall["total_cost"])
        self.assertEqual(sum(Decimal(b["total_cost"]) for b in overall["outcomes"].values()), expected)
        unattributed = Decimal(overall["outcomes"]["unattributed"]["total_cost"])
        for group in ("by_team", "by_task_type"):
            total = sum(Decimal(g["total_cost"]) for g in report[group].values())
            self.assertEqual(total + unattributed, expected)
        self.assertEqual(sum(Decimal(m["model_cost"]) for m in report["by_model"].values()),
                         Decimal(overall["model_cost"]))

    def test_deterministic_and_does_not_mutate_input(self):
        data = ledger((task(), run()), (task("t2"), run("r2", "t2")))
        before = copy.deepcopy(data)
        first = review.evaluate(data)
        self.assertEqual(data, before)
        data["tasks"].reverse()
        data["runs"].reverse()
        self.assertEqual(first, review.evaluate(data))


class OutcomeTests(unittest.TestCase):
    def assert_unverified(self, data):
        report = review.evaluate(reconcile(data))
        self.assertEqual(report["overall"]["accepted_tasks"], 0)
        self.assertEqual(report["tasks"][0]["outcome"], "unverified")
        self.assertTrue(report["provisional"])
        self.assertIn("UNVERIFIED_ACCEPTANCE", codes(report))

    def test_missing_verification(self):
        data = ledger()
        del data["tasks"][0]["verification"]
        self.assert_unverified(data)

    def test_self_verification(self):
        data = ledger()
        data["tasks"][0]["verification"]["reviewer"] = "worker"
        self.assert_unverified(data)

    def test_verification_before_later_run_is_stale(self):
        data = ledger()
        later = run("r2", cost="1")
        later["at"] = "2026-12-24T00:00:00Z"
        data["runs"].append(later)
        self.assert_unverified(data)

    def test_reverted_work_is_not_counted(self):
        data = ledger()
        data["tasks"][0]["outcome"] = "reverted"
        report = review.evaluate(data)
        self.assertEqual(report["overall"]["accepted_tasks"], 0)
        self.assertIn("REVERTED_OUTCOME", codes(report))

    def test_recent_pending_work_is_provisional_not_unproductive(self):
        data = ledger((task(outcome="pending"), run()))
        data["as_of"] = "2026-12-22T00:00:00Z"
        report = review.evaluate(data)
        self.assertTrue(report["provisional"])
        self.assertEqual(report["findings"], [])
        self.assertIsNone(report["overall"]["acceptance_rate_terminal"])

    def test_stale_pending_boundary(self):
        data = ledger((task(outcome="pending"), run()))
        data["as_of"] = "2026-12-24T08:59:59Z"
        self.assertNotIn("STALE_PENDING", codes(review.evaluate(data)))
        data["as_of"] = "2026-12-24T09:00:00Z"
        self.assertIn("STALE_PENDING", codes(review.evaluate(data)))

    def test_settlement_boundary_and_late_run(self):
        data = ledger()
        data["tasks"][0]["verification"]["at"] = "2026-12-29T00:00:00Z"
        late = run("r2", cost="2")
        late["at"] = "2026-12-28T12:00:00Z"
        data["runs"].append(late)
        data["as_of"] = "2026-12-29T00:00:00Z"
        self.assertTrue(review.evaluate(reconcile(data))["provisional"])
        data["as_of"] = "2026-12-30T00:00:00Z"
        report = review.evaluate(data)
        self.assertFalse(report["provisional"])
        self.assertEqual(report["overall"]["total_cost"], "12.00")

    def test_equivalent_timezones(self):
        data = ledger()
        expected = review.evaluate(data)
        data["tasks"][0]["started_at"] = "2026-12-21T13:00:00+04:00"
        self.assertEqual(review.evaluate(data), expected)

    def test_high_cost_includes_human_time_and_uses_strict_limit(self):
        data = ledger((task(minutes=60), run(cost="40")))
        data["policy"] = {"task_cost_limit": "100"}
        self.assertNotIn("HIGH_COST_TASK", codes(review.evaluate(data)))
        data["policy"]["task_cost_limit"] = "99"
        self.assertIn("HIGH_COST_TASK", codes(review.evaluate(data)))

    def test_off_topic_and_unknown_types_are_flagged(self):
        data = ledger((task("a", "off_topic"), run("a", "a")),
                      (task("b", kind="unknown"), run("b", "b")))
        self.assertTrue({"OFF_TOPIC_WORK", "UNKNOWN_TASK_TYPE"} <= set(codes(review.evaluate(data))))


class PeerTests(unittest.TestCase):
    def cohort(self, second_cost="30", second_outcome="accepted", complexity="medium", count=3):
        pairs = []
        for team, cost, outcome, level in (
            ("team-a", "10", "accepted", "medium"),
            ("team-b", second_cost, second_outcome, complexity),
        ):
            for i in range(count if team == "team-b" else 3):
                tid = f"{team}-{i}"
                pairs.append((task(tid, outcome, team=team, complexity=level), run(tid, tid, cost)))
        return ledger(*pairs)

    def test_comparable_team_outlier(self):
        report = review.evaluate(self.cohort())
        hits = [f for f in report["findings"] if f["code"] == "PEER_COST_OUTLIER"]
        self.assertEqual([f["subject"] for f in hits], ["team-b/feature/medium"])

    def test_different_complexity_is_not_compared(self):
        self.assertNotIn("PEER_COST_OUTLIER", codes(review.evaluate(self.cohort(complexity="high"))))

    def test_small_peer_sample_is_not_compared(self):
        self.assertNotIn("PEER_COST_OUTLIER", codes(review.evaluate(self.cohort(count=2))))

    def test_peer_with_no_accepted_work(self):
        self.assertIn("PEER_NO_ACCEPTED_WORK",
                      codes(review.evaluate(self.cohort(second_outcome="rejected"))))

    def test_pending_tasks_do_not_create_peer_sample(self):
        self.assertNotIn("PEER_NO_ACCEPTED_WORK",
                         codes(review.evaluate(self.cohort(second_outcome="pending"))))


class TrialTests(unittest.TestCase):
    def decide(self, item):
        data = ledger()
        data["model_trials"] = [item]
        return review.evaluate(data)

    def test_successful_trial_only_proposes_canary(self):
        report = self.decide(trial())
        result = report["model_trials"][0]
        self.assertEqual(result["decision"], "PROPOSE_CANARY")
        self.assertEqual(result["total_cost_saving_share"], "0.5000")
        self.assertEqual(report["overall"]["total_cost"], "10.00")

    def test_hidden_human_review_cost_blocks_downgrade(self):
        item = trial()
        for case in item["cases"]:
            case["candidate"]["human_review_minutes"] = 2
        result = self.decide(item)["model_trials"][0]
        self.assertEqual(result["decision"], "KEEP_BASELINE")
        self.assertEqual(result["total_cost_saving_share"], "-0.5000")

    def test_critical_failure_blocks_downgrade(self):
        item = trial()
        item["cases"][0]["candidate"].update(accepted=False, critical_failure=True)
        self.assertEqual(self.decide(item)["model_trials"][0]["decision"], "KEEP_BASELINE")

    def test_quality_regression_and_small_sample_block_downgrade(self):
        item = trial()
        item["cases"][0]["candidate"]["accepted"] = False
        result = self.decide(item)["model_trials"][0]
        self.assertEqual(result["decision"], "KEEP_BASELINE")
        self.assertEqual(result["acceptance_regressions"], 1)
        item = trial()
        item["cases"] = item["cases"][:4]
        self.assertEqual(self.decide(item)["model_trials"][0]["decision"], "KEEP_BASELINE")

    def test_invalid_trials_are_rejected(self):
        variants = []
        item = trial()
        item["split"] = "training"
        variants.append(item)
        item = trial()
        item["cases"][1]["id"] = "c0"
        variants.append(item)
        item = trial()
        item["cases"][0]["candidate"]["critical_failure"] = True
        variants.append(item)
        item = trial()
        item["candidate_model"] = "frontier"
        variants.append(item)
        for item in variants:
            with self.subTest(item=item), self.assertRaises(review.InputError):
                self.decide(item)


class ValidationTests(unittest.TestCase):
    def test_invalid_ledgers_fail_closed(self):
        def change(path, value):
            def apply(data):
                target = data
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
            return apply

        cases = {
            "negative cost": change(("runs", 0, "cost"), "-1"),
            "boolean cost": change(("runs", 0, "cost"), True),
            "nan": change(("runs", 0, "cost"), "NaN"),
            "infinity": change(("runs", 0, "cost"), "Infinity"),
            "excess precision": change(("runs", 0, "cost"), "0.0000001"),
            "float api input": change(("runs", 0, "cost"), 10.0),
            "billing mismatch": change(("billed_model_cost",), "11"),
            "naive time": change(("as_of",), "2026-12-30T00:00:00"),
            "reversed period": change(("period_end",), "2026-12-20T00:00:00Z"),
            "period end exclusive": change(("tasks", 0, "started_at"), "2026-12-28T00:00:00Z"),
            "unknown field": change(("tasks", 0, "prompt"), "unexpected"),
            "unknown outcome": change(("tasks", 0, "outcome"), "done"),
            "unknown task": change(("runs", 0, "allocations"), [{"task": "missing", "weight": 1}]),
            "zero weight": change(("runs", 0, "allocations"), [{"task": "t1", "weight": 0}]),
            "duplicate allocation": change(("runs", 0, "allocations"),
                                           [{"task": "t1", "weight": 1}, {"task": "t1", "weight": 2}]),
            "run before task": change(("runs", 0, "at"), "2026-12-21T08:00:00Z"),
            "future run": change(("runs", 0, "at"), "2026-12-31T00:00:00Z"),
            "late unattributed": change(("runs", 0), {**run(tid=None), "at": "2026-12-28T00:00:00Z"}),
            "null verification": change(("tasks", 0, "verification"), None),
            "future verification": change(("tasks", 0, "verification", "at"), "2027-01-01T00:00:00Z"),
            "bad policy": change(("policy",), {"peer_cost_ratio": "1"}),
            "unknown policy": change(("policy",), {"typo": 1}),
            "currency": change(("currency",), "usd"),
            "missing run": lambda d: d.update(runs=[], billed_model_cost="0"),
            "duplicate run": lambda d: d["runs"].append(copy.deepcopy(d["runs"][0])),
            "duplicate task": lambda d: d["tasks"].append(copy.deepcopy(d["tasks"][0])),
        }
        for name, mutate in cases.items():
            with self.subTest(name=name):
                data = ledger()
                mutate(data)
                with self.assertRaises(review.InputError):
                    review.evaluate(data)


class OutcomeCliTests(unittest.TestCase):
    def invoke(self, content, *args):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            path.write_text(content, encoding="utf-8")
            return subprocess.run([sys.executable, str(ROOT / "evals" / "outcome_review.py"),
                                   str(path), *args], capture_output=True, text=True)

    def test_cli_exit_codes(self):
        ok = self.invoke(json.dumps(ledger()))
        self.assertEqual(ok.returncode, 0, ok.stderr)
        needs_review = self.invoke((ROOT / "examples" / "outcome-review.json").read_text())
        self.assertEqual(needs_review.returncode, 10, needs_review.stderr)
        pending = ledger((task(outcome="pending"), run()))
        pending["as_of"] = "2026-12-22T00:00:00Z"
        self.assertEqual(self.invoke(json.dumps(pending)).returncode, 0)
        self.assertEqual(self.invoke(json.dumps(pending), "--require-final").returncode, 10)

    def test_cli_accepts_json_decimal_numbers(self):
        data = ledger((task(), run(cost=0.1)))
        data["billed_model_cost"] = 0.1
        result = self.invoke(json.dumps(data))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["overall"]["total_cost"], "0.10")

    def test_cli_rejects_duplicate_keys_and_nonfinite_json(self):
        for content in ('{"currency":"USD","currency":"EUR"}', '{"x":NaN}', "[]", "{bad"):
            with self.subTest(content=content):
                result = self.invoke(content)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("invalid ledger", result.stderr)


if __name__ == "__main__":
    unittest.main()
