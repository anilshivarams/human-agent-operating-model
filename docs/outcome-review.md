# Weekly Outcome Review for Agent Work

The Coordinator's weekly audit should answer what agent work delivered, not only how many tokens it consumed. This review is inspired by LangChain's [5 Questions Engineering Leaders Should Ask to Drive ROI](https://www.langchain.com/blog/engineering-leaders-roi) (29 December 2026). That article measures cost per completed task and cost per merged pull request, separates investigation work from spend with no outcome, and describes org-level model defaults as the main lever for matching model cost to task complexity.

[`evals/outcome_review.py`](../evals/outcome_review.py) applies that approach to coding and operational agents. It is an advisory, offline report: it does not stop agents, retire workflows, or change model defaults.

## Run It

```bash
python3 evals/outcome_review.py examples/outcome-review.json --require-final
```

| Outcome | Exit | Meaning |
|---|---|---|
| `OK` | 0 | Valid ledger with no findings; it may still be marked `provisional` |
| `REVIEW` | 10 | At least one finding, or a provisional report when `--require-final` is set |
| Invalid input | 2 | Malformed ledger, unknown reference, duplicate record, or billing mismatch |

## Accounting Rules

1. **Cohort by task start.** Include every task that started in `[period_start, period_end)`. Include all of its recorded runs up to `as_of`, even runs after the period ends. The billing total supplied by the caller must cover that same set of runs, including unattributed runs during the period. A mismatch rejects the ledger.
2. **Count every attempt.** Retries, rejected work, reversions, pending work, and unattributed runs remain in the numerator. If no task is accepted, unit cost is `null`, not zero.
3. **Split shared runs exactly.** A shared run lists positive integer weights per task. Costs use integer millionths of the currency unit. Largest-remainder allocation preserves the original amount, with task identifiers breaking ties.
4. **Require independent acceptance.** An `accepted` task counts only if its verification names an evidence record and a reviewer who did not contribute any run to that task, and the verification is not earlier than the latest run. Otherwise the task is reported as `unverified`.
5. **Recognize non-code outcomes.** An accepted investigation, review, or operational task counts just like an accepted feature. No pull request is required.
6. **Separate pending work from unproductive work.** Pending and unverified tasks make the report provisional. Rejected, reverted, inconclusive, and off-topic work is grouped as unproductive. Reverted work stays in the cost numerator and is removed from the accepted count.
7. **Include human review effort.** Multiply review minutes by the supplied hourly rate and round each task to the nearest millionth, half up. Set the rate to zero to report model cost only.

The overall ratio is:

```text
cost per accepted task =
  (all model cost + all human review cost) / independently accepted tasks
```

Team and task-type breakdowns use the same formula for their own tasks. Unattributed runs appear only in the overall report and the model breakdown. The model breakdown counts a shared run once and counts each task at most once per model; distinct-task counts can overlap across models. Human review cost is not assigned to a model.

## Input Schema

See the complete [synthetic example](../examples/outcome-review.json). Unknown fields and duplicate JSON keys are rejected.

| Object | Fields |
|---|---|
| Ledger | `period_start`, `period_end`, `as_of`, `currency`, `billed_model_cost`, `human_hourly_rate`, `tasks`, `runs`; optional `policy`, `model_trials` |
| Task | `id`, `team`, `type`, `complexity`, `started_at`, `outcome`, `human_review_minutes`; optional `verification` |
| Verification | `reviewer`, `evidence`, `at` |
| Run | `id`, `agent`, `model`, `at`, `cost`, `allocations` |
| Allocation | `task`, `weight`; use an empty list for an unattributed run |

- Task types: `feature`, `bug_fix`, `refactor`, `investigation`, `review`, `operations`, `unknown`.
- Complexity: `low`, `medium`, `high`.
- Outcomes: `accepted`, `pending`, `rejected`, `reverted`, `inconclusive`, `off_topic`.
- All timestamps require a timezone. All amounts use one currency; the tool does not convert currencies or support refunds.
- Monetary values support up to six decimal places. Decimal strings preserve precision. Python callers should pass strings, integers, or `Decimal`, not floats.
- Every task must have at least one run. Duplicate task or run identifiers are rejected rather than silently deduplicated.
- Use pseudonymous team and agent identifiers. Do not export prompts, credentials, or personal information into the ledger.

## Default Review Policy

Override any of these under the ledger's `policy` object. These are configurable starting values for this repository, not figures from the source article.

| Policy | Default | Rule |
|---|---|---|
| `settlement_hours` | 48 | Mark the report provisional until this long after the period ends |
| `pending_hours` | 72 | Flag a pending task when its age reaches this value |
| `max_unattributed_share` | 0.05 | Flag unattributed model cost above this share of all model cost |
| `max_unproductive_share` | 0.20 | Flag unproductive cost above this share of total cost |
| `task_cost_limit` | 250 | Flag a task whose model and human review cost exceeds this amount |
| `peer_cost_ratio` | 2 | Flag a team at or above this multiple of the lowest comparable peer unit cost |
| `min_peer_tasks` | 3 | Minimum terminal tasks per team for a peer comparison |
| `min_trial_cases` | 5 | Minimum paired held-out cases for a model trial |
| `min_trial_savings` | 0.10 | Minimum positive total-cost saving for a proposed model change |

Peer comparisons use only the same task type and complexity, exclude pending and unverified tasks, and ignore unknown task types. A team with no accepted comparable work is flagged separately when another eligible team accepted some. Findings are prompts for reviewing task scope, not individual performance ratings.

## Model Trials

Optional `model_trials` compare a baseline and a candidate on the same held-out cases. Each case records acceptance, model cost, human review minutes, and whether a critical failure occurred for both models. Trial costs are reported separately and are not added to the production ledger totals.

The tool returns `PROPOSE_CANARY` only when there are enough cases, the candidate accepts at least as many cases as the baseline and at least one case, the candidate has no critical failures, and its total cost saving meets the threshold. Otherwise it returns `KEEP_BASELINE`. Aggregate acceptance can stay the same while individual cases change, so the report also lists `acceptance_regressions` for human review.

In the synthetic example, 10 tasks incurred 151.00 in model cost and 85.00 in human review cost. Eight tasks were accepted, giving 29.50 per accepted task.

## Weekly Operating Loop

1. The Coordinator exports a pseudonymous ledger and reconciles it to billing (Tier 0).
2. The Coordinator resolves missing attribution and forwards findings to the human leader.
3. The human leader decides whether to narrow task scope, retire a workflow, or approve a model canary.
4. Any change to production model defaults follows the [approval matrix](../gates/approval-matrix.md). Record the previous default so the change can be rolled back.

## Limitations and Decision Rationale

Cost per accepted task is a unit-cost measure, not a calculation of financial ROI: it does not measure business value. The tool trusts the exported records and does not authenticate reviewers or verify that evidence exists.

The main alternative is to count every run attached to a merged pull request. That is simpler for coding teams, but it double counts shared runs unless they are split, and it treats useful investigations as having no outcome. Another alternative is to count only the cost of successful attempts, which hides retry and review costs.

The weakest assumption is that teams classify task type and complexity consistently. If they do not, compare trends within each team instead of comparing teams. Reversions recorded after a report is generated require rerunning that cohort with a newer snapshot.
