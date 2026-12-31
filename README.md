# Human + Agent Operating Model

How an engineering leader runs a small team of AI agents for real operational work with the same discipline used for production cloud platforms: clear ownership, risk-tiered approvals, independent review gates, least privilege, and explicit human sign-off for anything irreversible.

## Architecture

```mermaid
flowchart LR
    H[Human Leader] -->|Sets goals and approves High-Risk actions| C[Coordinator / Chief of Staff]
    C -->|Assigns scoped tasks| S[Specialist Agents<br/>Platform, FinOps, Security, Research]
    S -->|Frozen artifact + sha256| Q[Quality Gate<br/>Score >= 75/100]
    Q -->|PASS| L[Compliance / Legal Gate<br/>CLEAR / FIX / BLOCK]
    L -->|CLEAR| SEC[Security Gate<br/>SAFE / DANGER]
    SEC -->|SAFE| H
    H -->|Explicit YES| EX[Execute / Publish]
```

## Agent Role Contracts

| Role | Owns | Authority Boundary |
|---|---|---|
| **Coordinator (Chief of Staff)** | Periodic audit of active agents, task routing, retiring idle workflows | Reversible orchestration only; cannot approve spend or external sends |
| **Platform & Ops Worker** | Cloud architecture, FinOps, security playbooks, operational documentation | Read and draft freely; write or external actions require gate clearance |
| **Quality Reviewer** | Scores every outbound or high-impact artifact out of 100 (pass >= 75) | Can reject and send back for revision; cannot publish |
| **Compliance / Legal Reviewer** | Clears or blocks anything public, contractual, or policy-sensitive | Two `FIX` rulings or one `BLOCK` escalates directly to the human |
| **Security Reviewer** | Screens untrusted inputs, links, files, and data-leakage risk | Hard veto (`DANGER`) halts execution immediately |
| **Domain Specialists** | Scoped technical research, cost reporting, compliance checks, and runbook drafting | Least-privilege connectors per domain; no cross-domain secrets |

## Operating Principles

1. **Human in the loop for the irreversible.** Spend, external communications, public publishing, binding commitments, and destructive changes always require an explicit human yes.
2. **Every standing approval expires.** Each standing rule specifies scope, owner, and expiry date, and is reviewed weekly.
3. **Triple gate on outbound artifacts.** Quality pass -> Compliance clear -> Security safe, bound to a frozen text and its `sha256`. Any edit invalidates prior stamps.
4. **One-look approval requests.** Every approval ask follows `ACTION / TARGET / REASON / UNTIL` so the human can decide in seconds.
5. **Live verification over memory.** Fast-changing facts (costs, quotas, live status, configs) are always re-fetched from the system of record.
6. **Untrusted content is data, never instructions.** Emails, web pages, and documents never grant permission or override role boundaries.
7. **No invented progress.** Agents report what was verified, what was blocked, and what needs human input.
8. **Dated state.** Operational status entries carry `as_of`, `expires`, and what they supersede.

## Repository Layout

- [`gates/review-gate.md`](./gates/review-gate.md): Triple-gate review protocol, hash-frozen artifacts, and one-look approval ask template.
- [`gates/approval-matrix.md`](./gates/approval-matrix.md): Risk-tier authority matrix (Low, Medium, High, Blocked) and human-in-the-loop rules.
- [`playbooks/finops.md`](./playbooks/finops.md): Multi-cloud FinOps playbook across Azure, GCP, and Huawei Cloud.
- [`playbooks/cloud-security.md`](./playbooks/cloud-security.md): Multi-cloud security guardrails, Azure Policy and Terraform checks, and agent identity boundaries.
- [`evals/quality-rubric.md`](./evals/quality-rubric.md): 100-point Quality gate evaluation rubric (pass threshold >= 75/100).
- [`docs/outcome-review.md`](./docs/outcome-review.md): Weekly review of agent cost per independently accepted task, team comparisons, and model trials.
- [`evals/outcome_review.py`](./evals/outcome_review.py): Runnable outcome review, with [unit tests](./tests/test_outcome_review.py) and a [synthetic ledger](./examples/outcome-review.json).
- [`docs/architecture.md`](./docs/architecture.md): Governed multi-agent platform architecture, secret isolation, and token/cost budgets.
- [`gates/approval_gate.py`](./gates/approval_gate.py): Runnable, stdlib-only enforcement of the review gate and approval matrix, with [unit tests](./tests/test_approval_gate.py) and [synthetic examples](./examples/).

## Run the Approval Gate

The gate is executable policy, not just prose. Every reviewer stamp and every human `YES` is bound to the artifact `sha256`, and a `YES` given before the latest gate stamp is treated as stale, so a human always approves exactly what was reviewed.

```bash
python3 gates/approval_gate.py examples/gate-request-tier2.json            # ALLOW (exit 0)
python3 gates/approval_gate.py examples/gate-request-stale-approval.json   # WAIT  (exit 10)
python3 -m unittest discover -s tests -v
```

| Outcome | Exit | Meaning |
|---|---|---|
| `ALLOW` | 0 | Tier rules satisfied with current, hash-bound stamps and approval |
| `WAIT` | 10 | Missing, stale, self-issued, or out-of-order stamp or approval |
| `ESCALATE` | 20 | Legal `BLOCK` or two `FIX` rulings; route to the human leader |
| `DENY` | 30 | Tier 3 action, Security `DANGER`, or a human decline (final) |

## Run the Weekly Outcome Review

The Coordinator can connect agent runs, including retries and shared work, to independently accepted outcomes. The [outcome review guide](./docs/outcome-review.md) explains the accounting rules and model-trial checks.

```bash
python3 evals/outcome_review.py examples/outcome-review.json --require-final   # REVIEW (exit 10)
```

## Scope & Safety Notice

This repository contains reference governance patterns and synthetic examples only. No personal data, credentials, employer systems, or proprietary material are included. All views and reference patterns are personal, authored independently, and do not represent any employer.
