# Review Gate Protocol

Every outbound, public, or high-impact artifact produced by an agent passes through three independent review gates before it reaches the human leader for final sign-off. An agent never reviews its own work.

## 6-Step Triple-Gate Flow

1. **Freeze & Hash:** The authoring agent freezes the exact artifact text and records its `sha256` checksum. Any subsequent edit invalidates all prior stamps and restarts the gate.
2. **Quality Gate:** The Quality Reviewer scores the frozen artifact out of 100 using [`evals/quality-rubric.md`](../evals/quality-rubric.md) (clarity, factual grounding, security/confidentiality, and actionability). Minimum passing score is **75/100** with zero automatic-fail blockers.
3. **Compliance / Legal Gate:** The Compliance Reviewer returns `CLEAR`, `FIX` (with exact edit required), or `BLOCK`. Two `FIX` rulings on the same artifact or a single `BLOCK` escalates directly to the human leader.
4. **Security Gate:** The Security Reviewer screens untrusted links, quoted content, secret exposure, and data-leakage risk, returning `SAFE` or `DANGER`. A `DANGER` ruling halts execution immediately.
5. **Stamped Audit Log:** All three verdicts are recorded in the append-only gate log with a unique stamp ID (`AGENT-YYYYMMDD-NN`) and the artifact `sha256`. A missing stamp means the artifact waits.
6. **Human Sign-Off:** Only after all three stamps are present does the artifact reach the human leader for an explicit `YES` (or execute under a valid, non-expired standing approval that explicitly covers it). See [`gates/approval-matrix.md`](./approval-matrix.md) for risk-tier routing.

## One-Look Approval Ask Template

Every approval request sent to the human leader uses this exact 4-line format so decisions take seconds:

```text
ACTION: what will happen, exactly
TARGET: person, account, repository, file, or cloud service
REASON: why, with verified source, estimated cost, and consequence
UNTIL: when this approval expires (standing approvals only; omit for one-off actions)
```

## Synthetic Example

Scenario: A FinOps specialist proposes applying an off-hours scale-down schedule to a non-production Azure Kubernetes Service (AKS) node pool.

```text
STAMP_ID: AGENT-20261215-04
ARTIFACT: pr-nonprod-aks-schedule.tf
SHA256:   e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
QUALITY:  PASS (88/100)
LEGAL:    CLEAR
SECURITY: SAFE

ACTION: Merge Terraform PR #142 to scale non-prod AKS user node pool to 1 node between 20:00 and 07:00 UTC on weekdays
TARGET: Azure subscription sub-nonprod-platform / cluster aks-dev-01
REASON: 60-day utilization report shows <5% CPU overnight; estimated saving $1,150/month; zero prod SLO impact; reversible via PR revert
UNTIL:  One-off merge (schedule reviewed monthly)
```

## Machine-Enforced Invalidation

[`approval_gate.py`](./approval_gate.py) turns this protocol into a check an orchestrator can call before any execution step:

- **Hash binding:** stamps and approvals carry the artifact `sha256`; anything bound to an older hash is reported as stale and ignored.
- **Stale human approval:** a `YES` timestamped before the latest gate stamp does not count. This mirrors the practice of dismissing code-review approvals when new commits land, applied to human sign-off on agent work.
- **Exact scope:** the approval must name the same `ACTION` and `TARGET` as the request; a standing approval must match its action class, target glob, owner, and a future `UNTIL`.
- **Ordering and independence:** Quality, Legal, and Security stamps must be in sequence, and a stamp issued by the authoring agent is ignored.
