# Governed Multi-Agent Platform Architecture

This document describes how a human engineering leader orchestrates specialist AI agents with clear separation of duties, secret isolation, independent review gates, and bounded cost/usage controls.

## System Topology

```mermaid
flowchart TB
    subgraph CP[Control Plane]
        H[Human Leader<br/>Goals, Tier 2 Approvals, Final Veto]
        C[Coordinator / Chief of Staff<br/>Routing, Weekly Audit, Idle Cleanup]
        H <--> C
    end

    subgraph EP[Execution Plane: Least-Privilege Specialists]
        P[Platform & Ops Agent<br/>Scoped Cloud Read / Draft PR]
        F[FinOps Agent<br/>Billing Read Only]
        S[Security Research Agent<br/>Policy & Advisory Read Only]
    end

    subgraph GP[Governance Plane: Independent Gates]
        Q[Quality Gate<br/>100-pt Rubric >= 75]
        L[Compliance / Legal Gate<br/>CLEAR / FIX / BLOCK]
        SEC[Security Gate<br/>SAFE / DANGER]
        LOG[(Immutable Gate & Handoff Log<br/>Stamp ID + sha256)]
        Q --> L --> SEC --> LOG
    end

    subgraph OP[Observability & Controls]
        V[Secret Vault<br/>Per-Agent Scoped Credentials]
        B[Token & Cost Budgets<br/>Circuit Breakers & Expiry]
    end

    C --> P
    C --> F
    C --> S
    P --> Q
    F --> Q
    S --> Q
    LOG --> H
    V -.-> EP
    OP -.-> CP
```

## Separation of Duties

1. **Control Plane:** The Human Leader sets objectives, owns all Tier 2 irreversible approvals, and holds final veto. The Coordinator routes tasks, checks for duplicate work, and runs a weekly hygiene audit to retire unused routines or expired standing approvals.
2. **Execution Plane:** Specialist agents hold narrow domain scopes (Platform, FinOps, Security, Research). They read live systems of record and produce frozen artifacts, but they cannot self-approve or publish externally.
3. **Governance Plane:** Independent Quality, Compliance/Legal, and Security reviewers evaluate frozen artifacts by `sha256` hash. Every verdict is written to an append-only handoff log.

## Secret Isolation & Identity

- **No shared master credentials:** Each agent receives only the minimum connector scopes needed for its role (read-only by default).
- **Vault-backed secrets:** API tokens, signing keys, and service principal secrets stay inside the secret vault and are never written into prompts, Markdown outputs, or git history.
- **Commit identity hygiene:** Public repository commits use a GitHub `noreply` address (`<id>+<username>@users.noreply.github.com`) with email privacy enabled so personal addresses never enter version control.

## Cost, Token & Failure Controls

- **Training loop before automation:** A workflow runs manually first, gets corrected, becomes a documented playbook, and is automated only after it runs reliably by hand.
- **Failure circuit breaker:** If the same step fails twice, the agent stops, logs `BLOCKED` with the exact error, and notifies the Coordinator instead of burning tokens in a retry loop.
- **Bounded routines:** Every recurring check carries a clear schedule, cost justification, and expiry review date. Idle or low-ROI automations are retired during the weekly audit.
- **Outcome-based weekly review:** The Coordinator uses the [outcome review](./outcome-review.md) to reconcile model spend with independently accepted work and human review effort before proposing changes.

## State & Handoff Hygiene

- **Single source of truth:** Shared state lives in one dated ledger with `as_of`, `expires`, and superseding references so agents never act on stale status.
- **Append-only handoffs:** Completed steps log `[timestamp] [agent] DONE -> [artifact] -> next: [reviewer]` to keep ownership unambiguous.
